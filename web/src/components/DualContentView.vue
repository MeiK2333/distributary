<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton } from 'naive-ui'
import { h } from 'vue'
import CopyButton from '@/components/CopyButton.vue'

const props = defineProps<{
  input: string
  output: string
}>()

const emit = defineEmits<{ save: [field: 'input' | 'output', value: string] }>()

const { t } = useI18n()

// 每个数据格独立进入编辑态：editingField 为当前编辑的字段，draft 是编辑草稿
const editingField = ref<'input' | 'output' | null>(null)
const draft = ref('')

function startEdit(field: 'input' | 'output') {
  editingField.value = field
  draft.value = props[field]
}

function cancelEdit() {
  editingField.value = null
  draft.value = ''
}

function confirmEdit(field: 'input' | 'output') {
  if (draft.value === props[field]) {
    cancelEdit()
    return
  }
  emit('save', field, draft.value)
  // 保存结果由父组件回写 props；这里先退出编辑态
  editingField.value = null
  draft.value = ''
}

// 与 CopyButton 风格一致的内联 svg 图标
function svg(paths: string) {
  return () =>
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
      innerHTML: paths,
    })
}

const editIcon = svg('<path d="M4 20h4L19 9l-4-4L4 16v4z" /><path d="M13.5 6.5l4 4" />')
const confirmIcon = svg('<path d="M20 6L9 17l-5-5" />')
const cancelIcon = svg('<path d="M18 6L6 18M6 6l12 12" />')

const actionButton = (
  icon: ReturnType<typeof svg>,
  label: string,
  onClick: () => void,
  type: 'default' | 'primary' | 'error' = 'default',
) =>
  h(
    NButton,
    { size: 'tiny', quaternary: true, circle: true, type, title: label, 'aria-label': label, onClick },
    { icon },
  )
</script>

<template>
  <div class="dual-view">
    <div v-for="field in (['input', 'output'] as const)" :key="field" class="dual-cell">
      <div class="dual-cell-header">
        <span>{{ t(field === 'input' ? 'problem.inputFormat' : 'problem.outputFormat') }}</span>
        <div class="dual-cell-actions">
          <template v-if="editingField === field">
            <component
              :is="actionButton(confirmIcon, t('tests.save'), () => confirmEdit(field), 'primary')"
            />
            <component
              :is="actionButton(cancelIcon, t('tests.cancel'), () => cancelEdit(), 'error')"
            />
          </template>
          <template v-else>
            <component
              :is="actionButton(editIcon, t('tests.edit'), () => startEdit(field))"
            />
            <CopyButton :text="field === 'input' ? input : output" />
          </template>
        </div>
      </div>
      <textarea
        v-if="editingField === field"
        v-model="draft"
        class="dual-editor"
        rows="16"
      ></textarea>
      <pre v-else class="dual-text">{{ field === 'input' ? input : output }}</pre>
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
  display: flex;
  flex-direction: column;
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

.dual-cell-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.dual-text {
  margin: 0;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
  /* 测试数据以字母 / 数字为主，用等宽字体保证对齐与可读性 */
  font-family: ui-monospace, 'Cascadia Code', 'SF Mono', Consolas, Menlo, monospace;
  white-space: pre-wrap;
  overflow-wrap: break-word;
  max-height: 420px;
  overflow: auto;
}

.dual-editor {
  flex: 1;
  min-height: 320px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
  font-family: monospace;
  border: none;
  outline: none;
  resize: vertical;
  background: transparent;
  color: inherit;
}
</style>
