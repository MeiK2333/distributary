<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, NInput, NModal, NSpin, useMessage } from 'naive-ui'
import { getTestContent, updateTest, type TestContent, type TestItem } from '@/api/problems'
import { ApiError } from '@/api/request'
import DualContentView from '@/components/DualContentView.vue'

const props = defineProps<{
  displayId: string
  test: TestItem | null
  show: boolean
  /** 打开时直接进入编辑态（表格的编辑按钮用） */
  startInEdit?: boolean
}>()
const emit = defineEmits<{ 'update:show': [value: boolean]; saved: [] }>()

const { t } = useI18n()
const message = useMessage()

// 显隐与数据分开：关闭只收起弹窗，离场动画期间标题和内容仍在；数据在动画结束后再清
const loading = ref(false)
const content = ref<TestContent | null>(null)
const editing = ref(false)
const saving = ref(false)
const form = ref({ name: '', input: '', output: '' })

async function load() {
  if (!props.test) return
  loading.value = true
  try {
    content.value = await getTestContent(props.displayId, props.test.id)
    loading.value = false
    if (props.startInEdit) {
      form.value = { name: props.test.name, ...content.value }
      editing.value = true
    } else {
      editing.value = false
    }
  } catch (err) {
    // 转圈保持到离场动画结束，避免卡片先塌成空白
    emit('update:show', false)
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

watch(
  () => props.show,
  (show) => {
    if (show) load()
  },
)

function clearState() {
  loading.value = false
  content.value = null
  editing.value = false
  saving.value = false
}

function cancelEdit() {
  editing.value = false
}

// DualContentView 的原地单格编辑：只保存对应字段
async function saveField(field: 'input' | 'output', value: string) {
  if (!props.test) return
  try {
    await updateTest(props.displayId, props.test.id, { [field]: value })
    content.value = { ...content.value!, [field]: value }
    message.success(t('tests.updated'))
    emit('saved')
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

async function save() {
  if (!props.test) return
  if (!form.value.name.trim()) {
    message.error(t('tests.nameRequired'))
    return
  }
  saving.value = true
  try {
    await updateTest(props.displayId, props.test.id, { ...form.value })
    content.value = { input: form.value.input, output: form.value.output }
    editing.value = false
    message.success(t('tests.updated'))
    emit('saved')
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <n-modal
    :show="show"
    preset="card"
    style="width: 720px"
    :closable="false"
    @update:show="emit('update:show', $event)"
    @after-leave="clearState"
  >
    <!-- 显式 tabindex=0 给 vueuc FocusTrap 一个焦点落点：它不认 <button>，弹窗打开时若无可聚焦元素会把焦点放进 aria-hidden 哨兵（Chrome 告警） -->
    <div tabindex="0" class="modal-body">
      <n-spin v-if="loading" size="large" style="display: block; margin: 32px 0" />
      <template v-else-if="content">
        <dual-content-view
          v-if="!editing"
          :input="content.input"
          :output="content.output"
          @save="saveField"
        />
        <template v-else>
          <div class="name-row">
            <span class="name-label">{{ t('tests.name') }}</span>
            <n-input v-model:value="form.name" :maxlength="128" size="small" />
          </div>
          <div class="content-table">
            <div class="content-cell">
              <n-input
                v-model:value="form.input"
                type="textarea"
                :rows="16"
                class="content-editor"
              />
            </div>
            <div class="content-cell">
              <n-input
                v-model:value="form.output"
                type="textarea"
                :rows="16"
                class="content-editor"
              />
            </div>
          </div>
        </template>
        <div v-if="editing" class="footer-actions">
          <n-button size="small" :disabled="saving" @click="cancelEdit">
            {{ t('tests.cancel') }}
          </n-button>
          <n-button size="small" type="primary" :loading="saving" @click="save">
            {{ t('tests.save') }}
          </n-button>
        </div>
      </template>
    </div>
  </n-modal>
</template>

<style scoped>
.modal-body:focus {
  outline: none;
}

.name-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.name-label {
  font-size: 13px;
  white-space: nowrap;
}

.content-table {
  display: flex;
  border: 1px solid var(--border);
  border-radius: 4px;
  overflow: hidden;
}

.content-cell {
  flex: 1;
  min-width: 0;
}

.content-cell + .content-cell {
  border-left: 1px solid var(--border);
}

.content-cell-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 8px 4px 12px;
  font-size: 13px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
}

.content-cell-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.content-text {
  margin: 0;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 420px;
  overflow: auto;
}

.content-editor :deep(textarea) {
  font-family: monospace;
}

.footer-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
</style>
