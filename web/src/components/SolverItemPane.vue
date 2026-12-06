<script setup lang="ts">
import { computed, defineAsyncComponent, h, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NAlert, NButton, NPopconfirm, NSelect, NSwitch, NTag, useMessage } from 'naive-ui'
import { createCodeAsset, deleteCodeAsset, getCodeAsset, updateCodeAsset } from '@/api/problems'
import type { CodeAssetItem } from '@/api/problems'
import { ApiError } from '@/api/request'
import { streamSse } from '@/api/sse'
import CopyButton from '@/components/CopyButton.vue'

// 编辑器（CodeMirror）体积较大，按需加载
const CodeEditor = defineAsyncComponent(() => import('./code-editor/CodeEditor.vue'))

// 单条 Solver 的编辑块；solver 为 null 表示新建（直接进入编辑态）
const props = defineProps<{ displayId: string; solver: CodeAssetItem | null }>()

const emit = defineEmits<{
  // 新建成功 / 删除成功后让父级刷新列表
  changed: []
  // 本条被设为标程：父级把其它条目的开关同步置 false（后端互斥已生效，这里只同步显示）
  standardSet: []
}>()

const { t } = useI18n()
const message = useMessage()

const languageOptions = [
  { label: 'Python', value: 'python' },
  { label: 'C++', value: 'cpp' },
  { label: 'Java', value: 'java' },
]

// 期望判定结果：存短代号，与 expected 字段的 String(32) 匹配
const expectedOptions = [
  { label: 'AC', value: 'AC' },
  { label: 'WA', value: 'WA' },
  { label: 'TLE', value: 'TLE' },
  { label: 'MLE', value: 'MLE' },
  { label: 'OLE', value: 'OLE' },
  { label: 'RE', value: 'RE' },
]

const assetId = ref<number | null>(null)
const language = ref('python')
const code = ref('')
const standard = ref(false)
const expected = ref('AC')
// 保存后（或加载后）的基线；与当前值一致说明没有改动，禁用保存
const baseline = ref({ language: 'python', code: '', standard: false, expected: 'AC' })
const dirty = computed(
  () =>
    language.value !== baseline.value.language ||
    code.value !== baseline.value.code ||
    standard.value !== baseline.value.standard ||
    expected.value !== baseline.value.expected,
)
const saving = ref(false)
const editing = ref(false)

// 编译状态与轮询定时器要在 reset 之前就绪：watch(immediate) 首次执行 reset 就会用到
// idle：保存过但还没编译结果（旧数据）；building：保存后任务执行中；ok / failed：有结论
type BuildStatus = 'idle' | 'building' | 'ok' | 'failed'
const buildStatus = ref<BuildStatus>('idle')
const buildLog = ref('')
const POLL_INTERVAL_MS = 2000
const POLL_TIMEOUT_MS = 120 * 1000
let pollTimer: number | undefined
// SSE 订阅的取消句柄；建立失败时回退到旧轮询
let buildAbort: AbortController | null = null

function stopBuildPolling() {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer)
    pollTimer = undefined
  }
  if (buildAbort !== null) {
    buildAbort.abort()
    buildAbort = null
  }
}

function reset(solver: CodeAssetItem | null) {
  stopBuildPolling()
  assetId.value = solver?.id ?? null
  language.value = solver?.language ?? 'python'
  code.value = solver?.code ?? ''
  standard.value = solver?.standard ?? false
  expected.value = solver?.expected ?? 'AC'
  baseline.value = {
    language: language.value,
    code: code.value,
    standard: standard.value,
    expected: expected.value,
  }
  buildStatus.value = solver ? (solver.compiled ? 'ok' : solver.stderr ? 'failed' : 'idle') : 'idle'
  buildLog.value = solver?.stderr ?? ''
  editing.value = solver === null
}

watch(() => props.solver, reset, { immediate: true })

onBeforeUnmount(stopBuildPolling)

function startEditing() {
  editing.value = true
}

function cancelEditing() {
  // 回到只读基线，丢弃未保存的改动
  language.value = baseline.value.language
  code.value = baseline.value.code
  standard.value = baseline.value.standard
  expected.value = baseline.value.expected
  editing.value = false
}

// ---- 编译状态（与 SingleCodeAssetPane 一致） ----

const buildTagType = computed(() => {
  switch (buildStatus.value) {
    case 'ok':
      return 'success'
    case 'failed':
      return 'error'
    case 'building':
      return 'info'
    default:
      return 'default'
  }
})

const buildText = computed(() => t(`codeAssets.build_${buildStatus.value}`))

// 降级路径：SSE 不可用时按旧方式轮询编译结果
function startBuildPolling() {
  stopBuildPolling()
  buildStatus.value = 'building'
  buildLog.value = ''
  const deadline = Date.now() + POLL_TIMEOUT_MS
  const tick = async () => {
    if (assetId.value === null) return
    try {
      const item = await getCodeAsset(props.displayId, 'solver', assetId.value)
      if (item.compiled) {
        buildStatus.value = 'ok'
        buildLog.value = ''
        return
      }
      if (item.stderr) {
        buildStatus.value = 'failed'
        buildLog.value = item.stderr
        return
      }
    } catch {
      // 拉取失败不打断轮询，等下一次
    }
    if (Date.now() < deadline) {
      pollTimer = window.setTimeout(tick, POLL_INTERVAL_MS)
    } else {
      // 超时后停轮询，状态留 building，重新进 tab 会按库里结果显示
      stopBuildPolling()
    }
  }
  pollTimer = window.setTimeout(tick, POLL_INTERVAL_MS)
}

// 订阅编译进度 SSE（kind 固定 solver）：snapshot / done 带 { compiled, stderr }；
// 收到 done 前保持 building，超时（POLL_TIMEOUT_MS）或卸载时 abort
function startBuildWatch() {
  stopBuildPolling()
  buildStatus.value = 'building'
  buildLog.value = ''
  const id = assetId.value
  if (id === null) return
  const controller = new AbortController()
  buildAbort = controller
  let timer: number | undefined

  const finish = (after?: () => void) => {
    if (timer !== undefined) {
      window.clearTimeout(timer)
      timer = undefined
    }
    controller.abort()
    if (buildAbort === controller) buildAbort = null
    after?.()
  }

  const handleEvent = (_event: string, data: unknown) => {
    if (typeof data !== 'object' || data === null) return
    const { compiled, stderr } = data as { compiled?: boolean; stderr?: string }
    if (compiled) {
      finish(() => {
        buildStatus.value = 'ok'
        buildLog.value = ''
      })
    } else if (stderr) {
      finish(() => {
        buildStatus.value = 'failed'
        buildLog.value = stderr
      })
    }
    // progress（stage: compiling）可忽略，保持 building
  }

  // 超时兜底：状态留 building，重新进 tab 会按库里结果显示
  timer = window.setTimeout(() => finish(), POLL_TIMEOUT_MS)

  void (async () => {
    try {
      await streamSse(
        `/api/problems/${props.displayId}/solver/${id}/events`,
        handleEvent,
        { signal: controller.signal },
      )
    } catch {
      if (controller.signal.aborted) return
      // SSE 建立失败（非正常关闭）：回退到旧的轮询
      if (timer !== undefined) {
        window.clearTimeout(timer)
        timer = undefined
      }
      if (buildAbort === controller) buildAbort = null
      startBuildPolling()
    }
  })()
}

// 只有期望 AC 且编译通过的 solver 才能设为标程（已是标程的保持可关闭）
const canBeStandard = computed(() => expected.value === 'AC' && buildStatus.value === 'ok')

// 标程开关不受编辑态限制，改动立即落库；失败回滚
async function toggleStandard(value: boolean) {
  if (assetId.value === null) return
  const prev = standard.value
  standard.value = value
  try {
    await updateCodeAsset(props.displayId, 'solver', assetId.value, { standard: value })
    baseline.value = { ...baseline.value, standard: value }
    if (value) emit('standardSet')
  } catch (err) {
    standard.value = prev
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

async function save() {
  if (saving.value) return
  saving.value = true
  const payload = {
    language: language.value,
    code: code.value,
    standard: standard.value,
    expected: expected.value,
  }
  try {
    if (assetId.value !== null) {
      await updateCodeAsset(props.displayId, 'solver', assetId.value, payload)
      message.success(t('codeAssets.updated'))
      baseline.value = { ...payload }
      editing.value = false
      // 保存即触发后台编译，订阅直到有结论
      startBuildWatch()
    } else {
      await createCodeAsset(props.displayId, 'solver', payload)
      message.success(t('codeAssets.created'))
      emit('changed')
    }
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    saving.value = false
  }
}

const deleting = ref(false)

async function remove() {
  if (assetId.value === null || deleting.value) return
  deleting.value = true
  try {
    await deleteCodeAsset(props.displayId, 'solver', assetId.value)
    message.success(t('codeAssets.deleted'))
    emit('changed')
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    deleting.value = false
  }
}

// 图标按钮的 svg 内容（与 SingleCodeAssetPane 一致的风格）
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

const editIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M4 20h4L19 9l-4-4L4 16v4z' }),
    h('path', { d: 'M13.5 6.5l4 4' }),
  ])

const trashIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6' }),
  ])

const saveIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z' }),
    h('path', { d: 'M17 21v-8H7v8M7 3v5h8' }),
  ])

const cancelIcon = () => h('svg', iconProps, [h('path', { d: 'M18 6L6 18M6 6l12 12' })])
</script>

<template>
  <div class="solver-item">
    <div class="toolbar">
      <div class="toolbar-left">
        <n-select
          v-model:value="language"
          :options="languageOptions"
          size="small"
          style="width: 140px"
          :disabled="!editing"
        />
        <n-tag v-if="assetId !== null" size="small" :type="buildTagType" :bordered="false">
          {{ buildText }}
        </n-tag>
        <label class="inline-field">
          <span>{{ t('codeAssets.standard') }}</span>
          <n-switch
            :value="standard"
            size="small"
            :disabled="assetId === null || (!standard && !canBeStandard)"
            @update:value="toggleStandard"
          />
        </label>
        <label class="inline-field">
          <span>{{ t('codeAssets.expected') }}</span>
          <n-select
            v-model:value="expected"
            :options="expectedOptions"
            size="small"
            style="width: 140px"
            :disabled="!editing"
          />
        </label>
      </div>
      <div class="toolbar-actions">
        <CopyButton :text="code" />
        <n-button
          v-if="editing"
          size="tiny"
          quaternary
          circle
          :disabled="assetId === null"
          :title="t('codeAssets.cancel')"
          :aria-label="t('codeAssets.cancel')"
          @click="cancelEditing"
        >
          <template #icon><component :is="cancelIcon" /></template>
        </n-button>
        <n-button
          v-else
          size="tiny"
          quaternary
          circle
          type="primary"
          :title="t('codeAssets.edit')"
          :aria-label="t('codeAssets.edit')"
          @click="startEditing"
        >
          <template #icon><component :is="editIcon" /></template>
        </n-button>
        <n-popconfirm @positive-click="remove">
          <template #trigger>
            <n-button
              size="tiny"
              quaternary
              circle
              type="error"
              :loading="deleting"
              :disabled="assetId === null"
              :title="t('codeAssets.delete')"
              :aria-label="t('codeAssets.delete')"
            >
              <template #icon><component :is="trashIcon" /></template>
            </n-button>
          </template>
          {{ t('codeAssets.deleteConfirm') }}
        </n-popconfirm>
        <n-button
          size="tiny"
          quaternary
          circle
          type="primary"
          :loading="saving"
          :disabled="!editing || !dirty"
          :title="t('codeAssets.save')"
          :aria-label="t('codeAssets.save')"
          @click="save"
        >
          <template #icon><component :is="saveIcon" /></template>
        </n-button>
      </div>
    </div>
    <n-alert
      v-if="buildStatus === 'failed' && buildLog"
      type="error"
      :bordered="false"
      :title="t('codeAssets.buildFailedTitle')"
      style="margin-bottom: 12px"
    >
      <pre class="build-log">{{ buildLog }}</pre>
    </n-alert>
    <CodeEditor v-model="code" :language="language" :lines="24" :readonly="!editing" />
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 16px;
}

.inline-field {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--fg-muted);
}

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.build-log {
  margin: 0;
  max-height: 240px;
  overflow: auto;
  font-family: inherit;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
