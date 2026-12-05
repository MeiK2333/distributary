<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NAlert, NButton, NPopconfirm, NSelect, NTag, useMessage } from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  getCodeAsset,
  listCodeAssets,
  updateCodeAsset,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

// 编辑器（CodeMirror）体积较大，按需加载
const CodeEditor = defineAsyncComponent(() => import('./code-editor/CodeEditor.vue'))

const props = defineProps<{ displayId: string }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const languageOptions = [
  { label: 'Python', value: 'python' },
  { label: 'C++', value: 'cpp' },
  { label: 'Java', value: 'java' },
]

// 每题最多一个 Generator：有就加载进来编辑，没有就新建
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

// 只读 / 编辑模式：已有 Generator 加载后默认只读，点「编辑」进入；没有则直接新建（即编辑态）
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

function stopBuildPolling() {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer)
    pollTimer = undefined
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

// 保存 / 加载后轮询编译结果：compiled 置 true 或 stderr 有内容即有结论
function startBuildPolling() {
  stopBuildPolling()
  buildStatus.value = 'building'
  buildLog.value = ''
  const deadline = Date.now() + POLL_TIMEOUT_MS
  const tick = async () => {
    if (assetId.value === null) return
    try {
      const item = await getCodeAsset(props.displayId, 'generator', assetId.value)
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
    const data = await listCodeAssets(props.displayId, 'generator', 1, 1)
    const item = data.items[0]
    if (item) {
      assetId.value = item.id
      language.value = item.language
      code.value = item.code
      baseline.value = { language: item.language, code: item.code }
      buildStatus.value = item.compiled ? 'ok' : item.stderr ? 'failed' : 'idle'
      buildLog.value = item.stderr
    } else {
      // 没有数据，直接进入新建（编辑）模式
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

watch(() => props.displayId, load, { immediate: true })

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
      // 保存语义是「换行」：PATCH 返回新行，同步新 id
      const updated = await updateCodeAsset(props.displayId, 'generator', assetId.value, {
        language: language.value,
        code: code.value,
      })
      assetId.value = updated.id
      message.success(t('codeAssets.updated'))
    } else {
      const created = await createCodeAsset(props.displayId, 'generator', {
        language: language.value,
        code: code.value,
      })
      assetId.value = created.id
      message.success(t('codeAssets.created'))
    }
    // 保存即触发后台编译，轮询直到有结论
    baseline.value = { language: language.value, code: code.value }
    editing.value = false
    startBuildPolling()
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
    await deleteCodeAsset(props.displayId, 'generator', assetId.value)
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
      <n-button v-if="editing" size="small" :disabled="assetId === null" @click="cancelEditing">
        {{ t('codeAssets.cancel') }}
      </n-button>
      <n-button v-else size="small" type="primary" @click="startEditing">
        {{ t('codeAssets.edit') }}
      </n-button>
      <n-popconfirm @positive-click="remove">
        <template #trigger>
          <n-button size="small" :loading="deleting" :disabled="assetId === null">
            {{ t('codeAssets.delete') }}
          </n-button>
        </template>
        {{ t('codeAssets.deleteConfirm') }}
      </n-popconfirm>
      <n-button
        size="small"
        type="primary"
        :loading="saving"
        :disabled="!editing || !dirty"
        @click="save"
      >
        {{ t('codeAssets.save') }}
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
