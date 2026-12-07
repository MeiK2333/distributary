<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton } from 'naive-ui'
import { h } from 'vue'
import CopyButton from '@/components/CopyButton.vue'

const props = withDefaults(
  defineProps<{
    input: string
    output: string
    /** 是否允许原地编辑（概览的样例展示为只读） */
    editable?: boolean
  }>(),
  { editable: true },
)

const emit = defineEmits<{ save: [field: 'input' | 'output', value: string] }>()

const { t } = useI18n()

// 每个数据格独立进入编辑态：editingField 为当前编辑的字段，draft 是编辑草稿
const editingField = ref<'input' | 'output' | null>(null)
const draft = ref('')
// 正在保存的字段：确认后保持编辑态直到父组件回写 props（成功）或调用 cancelEdit（失败），
// 保存失败时草稿不丢
const savingField = ref<'input' | 'output' | null>(null)

function startEdit(field: 'input' | 'output') {
  editingField.value = field
  draft.value = props[field]
}

function cancelEdit() {
  editingField.value = null
  draft.value = ''
  savingField.value = null
}

defineExpose({ cancelEdit, endSaving: () => (savingField.value = null) })

function confirmEdit(field: 'input' | 'output') {
  if (draft.value === props[field]) {
    cancelEdit()
    return
  }
  savingField.value = field
  emit('save', field, draft.value)
}

// 父组件把保存值回写 props（成功）后自动退出编辑态
watch(
  () => [props.input, props.output] as const,
  ([input, output]) => {
    const field = savingField.value
    if (!field) return
    if ((field === 'input' ? input : output) === draft.value) cancelEdit()
    else savingField.value = null
  },
)

// 与 CopyButton 风格一致的内联 svg 图标（模板中以 icon slot 使用）
const iconProps = {
  viewBox: '0 0 24 24',
  width: 14,
  height: 14,
  fill: 'none',
  stroke: 'currentColor',
  'stroke-width': 1.8,
  'stroke-linecap': 'round' as const,
  'stroke-linejoin': 'round' as const,
  'aria-hidden': 'true',
}

function icon(paths: string) {
  return () => h('svg', { ...iconProps, innerHTML: paths })
}

const editIcon = icon('<path d="M4 20h4L19 9l-4-4L4 16v4z" /><path d="M13.5 6.5l4 4" />')
const confirmIcon = icon('<path d="M20 6L9 17l-5-5" />')
const cancelIcon = icon('<path d="M18 6L6 18M6 6l12 12" />')
</script>

<template>
  <div class="dual-view">
    <div v-for="field in ['input', 'output'] as const" :key="field" class="dual-cell">
      <div class="dual-cell-header">
        <span>{{ t(field === 'input' ? 'problem.inputFormat' : 'problem.outputFormat') }}</span>
        <div class="dual-cell-actions">
          <template v-if="editingField === field">
            <n-button
              size="tiny"
              quaternary
              circle
              type="primary"
              :loading="savingField === field"
              :disabled="savingField !== null && savingField !== field"
              :title="t('tests.save')"
              :aria-label="t('tests.save')"
              @click="confirmEdit(field)"
            >
              <template #icon>
                <component :is="confirmIcon" />
              </template>
            </n-button>
            <n-button
              size="tiny"
              quaternary
              circle
              type="error"
              :disabled="savingField === field"
              :title="t('tests.cancel')"
              :aria-label="t('tests.cancel')"
              @click="cancelEdit"
            >
              <template #icon>
                <component :is="cancelIcon" />
              </template>
            </n-button>
          </template>
          <template v-else>
            <n-button
              v-if="editable"
              size="tiny"
              quaternary
              circle
              :title="t('tests.edit')"
              :aria-label="t('tests.edit')"
              @click="startEdit(field)"
            >
              <template #icon>
                <component :is="editIcon" />
              </template>
            </n-button>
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
