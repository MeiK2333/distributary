<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NModal, NSpin, useMessage } from 'naive-ui'
import { getTestContent, updateTest, type TestContent, type TestItem } from '@/api/problems'
import { apiErrorMessage } from '@/utils/errorMessage'
import DualContentView from '@/components/DualContentView.vue'

const props = defineProps<{
  displayId: string
  test: TestItem | null
  show: boolean
}>()
const emit = defineEmits<{ 'update:show': [value: boolean]; saved: [] }>()

const { t } = useI18n()
const message = useMessage()

// 显隐与数据分开：关闭只收起弹窗，离场动画期间标题和内容仍在；数据在动画结束后再清
const loading = ref(false)
const content = ref<TestContent | null>(null)

async function load() {
  if (!props.test) return
  loading.value = true
  try {
    content.value = await getTestContent(props.displayId, props.test.id)
    loading.value = false
  } catch (err) {
    // 转圈保持到离场动画结束，避免卡片先塌成空白
    emit('update:show', false)
    message.error(apiErrorMessage(err, t))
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
}

// DualContentView 的原地单格编辑：只保存对应字段；失败时保留编辑态与草稿
const dualRef = ref<InstanceType<typeof DualContentView> | null>(null)

async function saveField(field: 'input' | 'output', value: string) {
  if (!props.test) return
  try {
    await updateTest(props.displayId, props.test.id, { [field]: value })
    content.value = { ...content.value!, [field]: value }
    message.success(t('tests.updated'))
    emit('saved')
  } catch (err) {
    dualRef.value?.endSaving()
    message.error(apiErrorMessage(err, t))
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
      <dual-content-view
        v-else-if="content"
        ref="dualRef"
        :input="content.input"
        :output="content.output"
        @save="saveField"
      />
    </div>
  </n-modal>
</template>

<style scoped>
.modal-body:focus {
  outline: none;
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
</style>
