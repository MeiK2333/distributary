<script setup lang="ts">
import { computed, defineAsyncComponent, h, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NAlert, NButton, NPopconfirm, NSelect, NTag, useMessage } from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  getCodeAsset,
  getSingleCodeAsset,
  updateCodeAsset,
  type CodeAssetKind,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { streamSse } from '@/api/sse'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

// 编辑器（CodeMirror）体积较大，按需加载
const CodeEditor = defineAsyncComponent(() => import('./code-editor/CodeEditor.vue'))

// 每题最多一个的代码资源（Generator / Validator / Checker）通用编辑面板；
// Solver 数量不限，仍走 CodeAssetPane 的表格
const props = defineProps<{ displayId: string; kind: CodeAssetKind }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const languageOptions = [
  { label: 'Python', value: 'python' },
  { label: 'C++', value: 'cpp' },
  { label: 'Java', value: 'java' },
]

// 有就加载进来默认只读，点「编辑」进入编辑模式；没有则直接新建（即编辑态）
const assetId = ref<number | null>(null)
const language = ref('python')
const code = ref('')
// 保存后（或加载后）的基线；与当前值一致说明没有改动，禁用保存
const baseline = ref({ language: 'python', code: '' })
const dirty = computed(
  () => language.value !== baseline.value.language || code.value !== baseline.value.code,
)
const loading = ref(false)
const saving = ref(false)
const editing = ref(false)

function startEditing() {
  editing.value = true
}

function cancelEditing() {
  // 回到只读基线，丢弃未保存的改动
  language.value = baseline.value.language
  code.value = baseline.value.code
  editing.value = false
}

// ---- 编译状态 ----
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

onBeforeUnmount(stopBuildPolling)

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
      const item = await getCodeAsset(props.displayId, props.kind, assetId.value)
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

// 订阅编译进度 SSE：snapshot / done 带 { compiled, stderr }；收到 done 前保持 building，
// 超时（POLL_TIMEOUT_MS）或卸载时 abort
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
        `/api/problems/${props.displayId}/${props.kind}/${id}/events`,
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

async function load() {
  if (!props.displayId) return
  loading.value = true
  stopBuildPolling()
  assetId.value = null
  language.value = 'python'
  code.value = ''
  baseline.value = { language: 'python', code: '' }
  buildStatus.value = 'idle'
  buildLog.value = ''
  editing.value = false
  try {
    const item = await getSingleCodeAsset(props.displayId, props.kind).catch((err) => {
      // 404 表示还没有这项资源，与列表为空同等对待
      if (err instanceof ApiError && err.status === 404) return null
      throw err
    })
    if (item) {
      assetId.value = item.id
      language.value = item.language
      code.value = item.code
      baseline.value = { language: item.language, code: item.code }
      buildStatus.value = item.compiled ? 'ok' : item.stderr ? 'failed' : 'idle'
      buildLog.value = item.stderr
    } else {
      editing.value = true
    }
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    loading.value = false
  }
}

watch(() => [props.displayId, props.kind] as const, load, { immediate: true })

watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

async function save() {
  if (saving.value) return
  saving.value = true
  try {
    if (assetId.value !== null) {
      await updateCodeAsset(props.displayId, props.kind, assetId.value, {
        language: language.value,
        code: code.value,
      })
      message.success(t('codeAssets.updated'))
    } else {
      const created = await createCodeAsset(props.displayId, props.kind, {
        language: language.value,
        code: code.value,
      })
      assetId.value = created.id
      message.success(t('codeAssets.created'))
    }
    // 保存即触发后台编译，订阅直到有结论
    baseline.value = { language: language.value, code: code.value }
    editing.value = false
    startBuildWatch()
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
    await deleteCodeAsset(props.displayId, props.kind, assetId.value)
    message.success(t('codeAssets.deleted'))
    stopBuildPolling()
    assetId.value = null
    code.value = ''
    buildStatus.value = 'idle'
    buildLog.value = ''
    // 删完回到新建（编辑）模式
    editing.value = true
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    deleting.value = false
  }
}

defineExpose({ load })

// 图标按钮的 svg 内容（与 CodeAssetPane 一致的风格）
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

const cancelIcon = () =>
  h('svg', iconProps, [h('path', { d: 'M18 6L6 18M6 6l12 12' })])
</script>

<template>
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
  gap: 12px;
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
