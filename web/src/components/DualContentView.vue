<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import CopyButton from '@/components/CopyButton.vue'

defineProps<{
  input: string
  output: string
}>()

const { t } = useI18n()
</script>

<template>
  <div class="dual-view">
    <div class="dual-cell">
      <div class="dual-cell-header">
        <span>{{ t('problem.inputFormat') }}</span>
        <CopyButton :text="input" />
      </div>
      <pre class="dual-text">{{ input }}</pre>
    </div>
    <div class="dual-cell">
      <div class="dual-cell-header">
        <span>{{ t('problem.outputFormat') }}</span>
        <CopyButton :text="output" />
      </div>
      <pre class="dual-text">{{ output }}</pre>
    </div>
  </div>
</template>

<style scoped>
.dual-view {
  display: flex;
  border: 1px solid var(--border);
  border-radius: 4px;
  overflow: hidden;
}

.dual-cell {
  flex: 1;
  min-width: 0;
}

.dual-cell + .dual-cell {
  border-left: 1px solid var(--border);
}

.dual-cell-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 8px 4px 12px;
  font-size: 13px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
}

.dual-text {
  margin: 0;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 420px;
  overflow: auto;
}
</style>
