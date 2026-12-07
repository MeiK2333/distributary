<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NModal, NSpin, NTabPane, NTabs, useMessage } from 'naive-ui'
import { getTestDiagnostics, type TestDiagnostics, type TestItem } from '@/api/problems'
import { ApiError } from '@/api/request'

const props = defineProps<{
  displayId: string
  test: TestItem | null
  show: boolean
}>()
const emit = defineEmits<{ 'update:show': [value: boolean] }>()

const { t } = useI18n()
const message = useMessage()

// 显隐与数据分开：关闭只收起弹窗，离场动画期间标题和内容仍在；数据在动画结束后再清
const loading = ref(false)
const diagnostics = ref<TestDiagnostics | null>(null)

async function load() {
  if (!props.test) return
  loading.value = true
  try {
    diagnostics.value = await getTestDiagnostics(props.displayId, props.test.id)
    loading.value = false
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
  diagnostics.value = null
}

// 四个阶段固定展示：label 是 i18n key，stdout / stderr 取对应字段；
// 某阶段无输出（未执行，或 validator 之类静默通过）时显示占位说明
type StageKey = 'generator' | 'validator' | 'solver' | 'checker'

const stages = computed(() => {
  const data = diagnostics.value
  if (!data) return []
  return (['generator', 'validator', 'solver', 'checker'] as StageKey[]).map(
    (stage) => ({
      stage,
      stdout: data[`${stage}_stdout`],
      stderr: data[`${stage}_stderr`],
    }),
  )
})
</script>

<template>
  <n-modal
    :show="show"
    preset="card"
    style="width: 720px"
    :title="t('tests.diagnosticsTitle', { name: test?.name ?? '' })"
    :closable="false"
    @update:show="emit('update:show', $event)"
    @after-leave="clearState"
  >
    <!-- 显式 tabindex=0 给 vueuc FocusTrap 一个焦点落点：它不认 <button>，弹窗打开时若无可聚焦元素会把焦点放进 aria-hidden 哨兵（Chrome 告警） -->
    <div tabindex="0" class="modal-body">
      <n-spin v-if="loading" size="large" style="display: block; margin: 32px 0" />
      <p v-else-if="stages.length === 0" class="empty">{{ t('tests.diagnosticsEmpty') }}</p>
      <n-tabs v-else type="line" size="small" animated>
        <n-tab-pane
          v-for="item in stages"
          :key="item.stage"
          :name="item.stage"
          :tab="t(`tests.stage_${item.stage}`)"
        >
          <template v-if="item.stdout !== ''">
            <div class="stream-label">{{ t('tests.diagnosticsStdout') }}</div>
            <pre class="stream">{{ item.stdout }}</pre>
          </template>
          <template v-if="item.stderr !== ''">
            <div class="stream-label stream-label-error">
              {{ t('tests.diagnosticsStderr') }}
            </div>
            <pre class="stream stream-error">{{ item.stderr }}</pre>
          </template>
          <p v-if="item.stdout === '' && item.stderr === ''" class="empty-stream">
            {{ t('tests.diagnosticsNone') }}
          </p>
        </n-tab-pane>
      </n-tabs>
    </div>
  </n-modal>
</template>

<style scoped>
.modal-body:focus {
  outline: none;
}

.empty {
  margin: 24px 0;
  text-align: center;
  color: var(--bg);
  opacity: 0.7;
}

.empty-stream {
  margin: 12px 0;
  color: var(--bg);
  opacity: 0.7;
}

.stream-label {
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 4px;
}

.stream-label-error {
  margin-top: 12px;
}

.stream {
  margin: 0;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 300px;
  overflow: auto;
  background: var(--bg);
  border-radius: 4px;
}

.stream-error {
  color: #d03050;
}
</style>
