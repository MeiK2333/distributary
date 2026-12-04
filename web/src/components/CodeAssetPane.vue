<script setup lang="ts">
import { computed, defineAsyncComponent, h, onUnmounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NAlert,
  NButton,
  NCollapse,
  NCollapseItem,
  NDataTable,
  NForm,
  NFormItem,
  NModal,
  NPopconfirm,
  NSelect,
  NSwitch,
  NTag,
  NTooltip,
  useMessage,
  type DataTableColumns,
  type PaginationProps,
  type SelectOption,
} from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  getSolverRun,
  listCodeAssets,
  listTests,
  startSolverRun,
  updateCodeAsset,
  type CodeAssetItem,
  type CodeAssetKind,
  type SolverRun,
  type SolverRunBrief,
  type SolverTestResult,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

// 编辑器（CodeMirror）体积较大，按需加载
const CodeEditor = defineAsyncComponent(() => import('./code-editor/CodeEditor.vue'))

const props = defineProps<{
  displayId: string
  kind: CodeAssetKind
  /** 是否存在标记为标程的 Solver；Generator 的执行按钮依赖它置灰 */
  hasStandardSolver?: boolean
}>()

const emit = defineEmits<{ changed: []; testsChanged: [] }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const items = ref<CodeAssetItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

async function load() {
  if (!props.displayId) return
  loading.value = true
  try {
    const data = await listCodeAssets(props.displayId, props.kind, page.value, pageSize.value)
    items.value = data.items
    total.value = data.total
    syncRuns()
    if (isSolver.value) {
      // 状态列的 n/N 需要测试点总数
      listTests(props.displayId, 1, 1)
        .then((tests) => (testTotal.value = tests.total))
        .catch(() => {})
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

watch(() => [props.displayId, props.kind, page.value] as const, load, { immediate: true })

watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

function formatTime(value: string): string {
  return new Date(value).toLocaleString()
}

// ---- 查看代码 ----

// 显隐与数据分开：关闭只收起 showView，离场动画期间内容仍在；viewBox 在动画结束后再清
const showView = ref(false)
const viewBox = ref<CodeAssetItem | null>(null)

function openView(row: CodeAssetItem) {
  viewBox.value = row
  showView.value = true
}

// 查看弹窗的编辑器高度随代码行数伸缩
const viewLines = computed(() => {
  const code = viewBox.value?.code ?? ''
  return Math.min(24, Math.max(3, code.split('\n').length))
})

// ---- 编辑 / 新增共用表单 ----

const showForm = ref(false)
const editing = ref<CodeAssetItem | null>(null)
const saving = ref(false)
const form = reactive({
  language: 'python',
  code: '',
  standard: false,
  expected: 'ACCEPTED',
})

const isSolver = computed(() => props.kind === 'solver')

// OJ 判定全称，与 distributary.core.verdict.Verdict 的取值一致
// COMPILE_ERROR / SYSTEM_ERROR 对 solver 没有意义，不作为期望结果
const expectedOptions = [
  'ACCEPTED',
  'WRONG_ANSWER',
  'RUNTIME_ERROR',
  'TIME_LIMIT_EXCEEDED',
  'MEMORY_LIMIT_EXCEEDED',
  'OUTPUT_LIMIT_EXCEEDED',
].map((v) => ({ label: v, value: v }))

// 期望结果 / 判定 → n-tag 类型（颜色）
const expectedTagType: Record<string, 'success' | 'error' | 'warning' | 'default'> = {
  ACCEPTED: 'success',
  WRONG_ANSWER: 'error',
  COMPILE_ERROR: 'error',
  RUNTIME_ERROR: 'error',
  TIME_LIMIT_EXCEEDED: 'warning',
  MEMORY_LIMIT_EXCEEDED: 'warning',
  OUTPUT_LIMIT_EXCEEDED: 'warning',
  SYSTEM_ERROR: 'default',
}

// 下拉选项与选中值都用带色 tag 展示
function renderExpectedLabel(option: SelectOption) {
  return h(
    NTag,
    { size: 'small', type: expectedTagType[option.value as string] ?? 'default' },
    { default: () => option.label },
  )
}

const languageOptions = [
  { label: 'Python', value: 'python' },
  { label: 'C++', value: 'cpp' },
  { label: 'Java', value: 'java' },
]

// 语言 key → 展示名
function languageLabel(key: string): string {
  const found = languageOptions.find((option) => option.value === key)
  return found ? found.label : key
}

function openCreate() {
  editing.value = null
  form.language = 'python'
  form.code = ''
  form.standard = false
  form.expected = 'ACCEPTED'
  showForm.value = true
}

function openEdit(row: CodeAssetItem) {
  editing.value = row
  form.language = row.language
  form.code = row.code
  form.standard = row.standard ?? false
  form.expected = row.expected || 'ACCEPTED'
  showForm.value = true
}

async function submitForm() {
  if (!form.language) {
    message.error(t('codeAssets.languageRequired'))
    return
  }
  if (isSolver.value && form.standard && form.expected !== 'ACCEPTED') {
    message.error(t('codeAssets.standardRequiresAc'))
    return
  }
  saving.value = true
  const payload = isSolver.value
    ? { language: form.language, code: form.code, standard: form.standard, expected: form.expected }
    : { language: form.language, code: form.code }
  try {
    if (editing.value) {
      await updateCodeAsset(props.displayId, props.kind, editing.value.id, payload)
      message.success(t('codeAssets.updated'))
    } else {
      await createCodeAsset(props.displayId, props.kind, payload)
      message.success(t('codeAssets.created'))
    }
    showForm.value = false
    // solver 增删改会影响标程状态，通知父组件刷新
    if (isSolver.value) emit('changed')
    await load()
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    saving.value = false
  }
}

// ---- 行内字段切换（仅 solver）：先让 switch 更新，请求失败后回滚并报错 ----

async function updateField(row: CodeAssetItem, field: 'standard', value: boolean) {
  const prev = row.standard
  row.standard = value
  try {
    Object.assign(
      row,
      await updateCodeAsset(props.displayId, props.kind, row.id, { [field]: value }),
    )
    // 标程互斥：设为标程后，其余行的开关同步置 false
    if (value) {
      for (const other of items.value) {
        if (other.id !== row.id) other.standard = false
      }
    }
    emit('changed')
  } catch (err) {
    row.standard = prev
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

// ---- 执行（仅 solver）：触发、轮询、结果 ----

const runs = ref<Record<number, SolverRun>>({})
const triggering = ref<Record<number, boolean>>({})
const testTotal = ref(0)
const timers = new Map<number, number>()

const isActive = (run: SolverRunBrief | undefined | null) =>
  run?.status === 'pending' || run?.status === 'running'

function stopPoll(solverId: number) {
  const timer = timers.get(solverId)
  if (timer !== undefined) {
    window.clearInterval(timer)
    timers.delete(solverId)
  }
}

onUnmounted(() => timers.forEach((timer) => window.clearInterval(timer)))

async function loadRun(solverId: number, runId: number): Promise<SolverRun | undefined> {
  try {
    const run = await getSolverRun(props.displayId, solverId, runId)
    runs.value[solverId] = run
    return run
  } catch {
    stopPoll(solverId)
    return undefined
  }
}

function poll(solverId: number, runId: number) {
  stopPoll(solverId)
  const tick = async () => {
    const run = await loadRun(solverId, runId)
    if (run && !isActive(run)) {
      stopPoll(solverId)
      // 标程可能回写了 .ans / verified，通知父组件刷新 Tests 面板与 Samples
      if (items.value.find((item) => item.id === solverId)?.standard) emit('testsChanged')
    }
  }
  void tick()
  timers.set(solverId, window.setInterval(tick, 1000))
}

// 列表刷新后按 last_run 恢复：仍在活动的继续轮询，已结束的取一次完整结果用于摘要
function syncRuns() {
  if (!isSolver.value) return
  for (const row of items.value) {
    const brief = row.last_run
    if (runs.value[row.id]?.id === brief?.id) continue
    delete runs.value[row.id]
    stopPoll(row.id)
    if (!brief) continue
    if (isActive(brief)) poll(row.id, brief.id)
    else void loadRun(row.id, brief.id)
  }
}

async function runSolver(row: CodeAssetItem, overwriteAnswers = false) {
  triggering.value[row.id] = true
  try {
    const run = await startSolverRun(props.displayId, row.id, overwriteAnswers)
    runs.value[row.id] = run
    showResult.value = false
    poll(row.id, run.id)
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) message.error(t('codeAssets.runInProgress'))
    else message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    triggering.value[row.id] = false
  }
}

const showResult = ref(false)
const resultRow = ref<CodeAssetItem | null>(null)
const resultRun = computed(() => (resultRow.value ? runs.value[resultRow.value.id] : undefined))

function openResult(row: CodeAssetItem) {
  resultRow.value = row
  showResult.value = true
  if (!runs.value[row.id] && row.last_run) void loadRun(row.id, row.last_run.id)
}

const runOf = (row: CodeAssetItem): SolverRunBrief | SolverRun | undefined =>
  runs.value[row.id] ?? row.last_run ?? undefined

function runStatusText(run: SolverRunBrief | SolverRun): string {
  const results = 'results' in run ? run.results : []
  if (run.status === 'pending') return t('codeAssets.runPending')
  if (run.status === 'running') {
    return results.length === 0 && !run.build_status
      ? t('codeAssets.runBuilding')
      : t('codeAssets.runRunning', { done: results.length, total: testTotal.value })
  }
  if (run.status === 'error') return t('codeAssets.runError')
  if (run.build_status === 'COMPILE_ERROR') return t('codeAssets.runBuildFailed')
  return `${run.ok ? '✓' : '✗'} ${results.filter((r) => r.matched).length}/${results.length}`
}

function runStatusType(run: SolverRunBrief | SolverRun): 'info' | 'success' | 'error' {
  if (isActive(run)) return 'info'
  return run.status === 'done' && run.ok ? 'success' : 'error'
}

function statusCell(row: CodeAssetItem) {
  const run = runOf(row)
  if (!run) return '—'
  return h(
    NTag,
    {
      size: 'small',
      type: runStatusType(run),
      bordered: false,
      style: runs.value[row.id] ? 'cursor: pointer' : undefined,
      onClick: () => openResult(row),
    },
    { default: () => runStatusText(run) },
  )
}

const boolTag = (value: boolean) =>
  h(NTag, { size: 'small', type: value ? 'success' : 'default', bordered: false }, () =>
    value ? '✓' : '—',
  )

const resultColumns = computed<DataTableColumns<SolverTestResult>>(() => [
  { title: t('codeAssets.testName'), key: 'name', minWidth: 100 },
  {
    title: t('codeAssets.verdict'),
    key: 'verdict',
    width: 210,
    render: (row) =>
      h(
        NTag,
        { size: 'small', type: expectedTagType[row.verdict] ?? 'default' },
        {
          default: () => row.verdict,
        },
      ),
  },
  { title: t('codeAssets.cpuMs'), key: 'cpu_time_ms', width: 90 },
  { title: t('codeAssets.wallMs'), key: 'time_ms', width: 90 },
  {
    title: t('codeAssets.memoryKiB'),
    key: 'memory_bytes',
    width: 110,
    render: (row) => Math.round(row.memory_bytes / 1024),
  },
  {
    title: t('codeAssets.matched'),
    key: 'matched',
    width: 90,
    render: (row) => boolTag(row.matched),
  },
  {
    title: t('codeAssets.compared'),
    key: 'compared',
    width: 90,
    render: (row) => boolTag(row.compared),
  },
])

// ---- 删除 ----

const deleting = ref(false)

async function remove(row: CodeAssetItem) {
  deleting.value = true
  try {
    await deleteCodeAsset(props.displayId, props.kind, row.id)
    message.success(t('codeAssets.deleted'))
    if (isSolver.value) emit('changed')
    await load()
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    deleting.value = false
  }
}

// 图标按钮的 svg 内容（与 TestsPane 一致的风格）
const iconProps = {
  viewBox: '0 0 24 24',
  width: 16,
  height: 16,
  fill: 'none',
  stroke: 'currentColor',
  'stroke-width': 1.8,
  'stroke-linecap': 'round' as const,
  'stroke-linejoin': 'round' as const,
  'aria-hidden': 'true',
}

const eyeIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z' }),
    h('circle', { cx: 12, cy: 12, r: 3 }),
  ])

const editIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M4 20h4L19 9l-4-4L4 16v4z' }),
    h('path', { d: 'M13.5 6.5l4 4' }),
  ])

const trashIcon = () =>
  h('svg', iconProps, [h('path', { d: 'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6' })])

const playIcon = () => h('svg', iconProps, [h('path', { d: 'M7 4l13 8-13 8z' })])

function iconButton(
  icon: () => ReturnType<typeof h>,
  onClick: () => void,
  type?: 'error',
  disabled?: boolean,
) {
  return h(
    NButton,
    { size: 'small', quaternary: true, circle: true, type, disabled, onClick },
    { icon },
  )
}

function actionsCell(row: CodeAssetItem) {
  const buttons: ReturnType<typeof iconButton>[] = []
  // 执行仅 Generator / Solver 有意义，放在最前；无标程时置灰并提示原因
  if (props.kind === 'generator' || props.kind === 'solver') {
    const runDisabled = props.kind === 'generator' && !props.hasStandardSolver
    const running = props.kind === 'solver' && (triggering.value[row.id] || isActive(runOf(row)))
    const runButton = iconButton(
      playIcon,
      () => (props.kind === 'solver' ? void runSolver(row) : undefined),
      undefined,
      runDisabled || running,
    )
    if (runDisabled) {
      buttons.push(
        h(NTooltip, null, {
          trigger: () => h('span', [runButton]),
          default: () => t('codeAssets.runNeedsStandard'),
        }),
      )
    } else {
      buttons.push(runButton)
    }
  }
  buttons.push(iconButton(eyeIcon, () => openView(row)))
  buttons.push(
    iconButton(editIcon, () => openEdit(row)),
    h(
      NPopconfirm,
      { onPositiveClick: () => remove(row) },
      {
        trigger: () => iconButton(trashIcon, () => undefined, 'error'),
        default: () => t('codeAssets.deleteConfirm'),
      },
    ),
  )
  return h('div', { class: 'row-actions' }, buttons)
}

const columns = computed<DataTableColumns<CodeAssetItem>>(() => {
  const common: DataTableColumns<CodeAssetItem> = [
    {
      title: t('codeAssets.language'),
      key: 'language',
      width: 110,
      render: (row) => languageLabel(row.language),
    },
  ]
  if (isSolver.value) {
    common.push(
      {
        title: t('codeAssets.standard'),
        key: 'standard',
        width: 90,
        render: (row) =>
          h(NSwitch, {
            value: row.standard ?? false,
            size: 'small',
            disabled: row.expected !== 'ACCEPTED',
            onUpdateValue: (value: boolean) => updateField(row, 'standard', value),
          }),
      },
      {
        title: t('codeAssets.expected'),
        key: 'expected',
        width: 160,
        render: (row) =>
          row.expected
            ? h(
                NTag,
                { size: 'small', type: expectedTagType[row.expected] ?? 'default' },
                { default: () => row.expected },
              )
            : '—',
      },
      {
        title: t('codeAssets.runStatus'),
        key: 'last_run',
        width: 130,
        render: statusCell,
      },
    )
  }
  common.push(
    {
      title: t('codeAssets.updatedAt'),
      key: 'updated_at',
      width: 170,
      render: (row) => formatTime(row.updated_at),
    },
    {
      title: t('codeAssets.createdAt'),
      key: 'created_at',
      width: 170,
      render: (row) => formatTime(row.created_at),
    },
    {
      title: t('codeAssets.actions'),
      key: 'actions',
      width: 130,
      render: actionsCell,
    },
  )
  return common
})

const pagination = computed<PaginationProps>(() => ({
  page: page.value,
  pageSize: pageSize.value,
  itemCount: total.value,
  showSizePicker: true,
  pageSizes: [10, 20, 50, 100],
  prefix: ({ itemCount }) => t('problems.totalItems', { total: itemCount ?? 0 }),
  onChange: (target: number) => {
    page.value = target
  },
  onUpdatePageSize: (size: number) => {
    pageSize.value = size
    if (page.value !== 1) {
      page.value = 1
    } else {
      load()
    }
  },
}))
</script>

<template>
  <div class="toolbar">
    <n-button type="primary" size="small" @click="openCreate">
      {{ t('codeAssets.add') }}
    </n-button>
  </div>
  <n-data-table
    :columns="columns"
    :data="items"
    :loading="loading"
    :pagination="pagination"
    remote
  />
  <n-modal v-model:show="showView" preset="card" style="width: 720px" @after-leave="viewBox = null">
    <template v-if="viewBox">
      <div class="view-meta">
        <span>{{ t('codeAssets.language') }}: {{ viewBox.language }}</span>
        <CopyButton :text="viewBox.code" />
      </div>
      <CodeEditor
        :model-value="viewBox.code"
        :language="viewBox.language"
        :lines="viewLines"
        readonly
      />
    </template>
  </n-modal>
  <n-modal
    v-model:show="showResult"
    preset="card"
    style="width: min(960px, 92vw)"
    :title="t('codeAssets.runResult')"
    @after-leave="resultRow = null"
  >
    <template v-if="resultRun">
      <n-alert v-if="resultRun.error" type="error" :bordered="false" style="margin-bottom: 12px">
        {{ resultRun.error }}
      </n-alert>
      <n-collapse v-if="resultRun.build_log" style="margin-bottom: 12px">
        <n-collapse-item :title="t('codeAssets.buildLog')" name="log">
          <pre class="build-log">{{ resultRun.build_log }}</pre>
        </n-collapse-item>
      </n-collapse>
      <n-data-table
        v-if="resultRun.results.length"
        :columns="resultColumns"
        :data="resultRun.results"
        size="small"
      />
    </template>
    <template v-if="resultRow?.standard" #footer>
      <n-popconfirm @positive-click="runSolver(resultRow, true)">
        <template #trigger>
          <n-button size="small" type="warning" :loading="triggering[resultRow.id]">
            {{ t('codeAssets.overwriteAndRerun') }}
          </n-button>
        </template>
        {{ t('codeAssets.overwriteConfirm') }}
      </n-popconfirm>
    </template>
  </n-modal>
  <n-modal
    v-model:show="showForm"
    preset="card"
    style="width: min(960px, 92vw)"
    :title="editing ? t('codeAssets.edit') : t('codeAssets.add')"
  >
    <n-form label-placement="top">
      <n-form-item :label="t('codeAssets.language')" required>
        <n-select v-model:value="form.language" :options="languageOptions" />
      </n-form-item>
      <n-form-item :label="t('codeAssets.code')">
        <CodeEditor v-model="form.code" :language="form.language" />
      </n-form-item>
      <template v-if="isSolver">
        <n-form-item :label="t('codeAssets.standard')">
          <n-switch v-model:value="form.standard" />
        </n-form-item>
        <n-form-item :label="t('codeAssets.expected')">
          <n-select
            v-model:value="form.expected"
            :options="expectedOptions"
            :render-label="renderExpectedLabel"
          />
        </n-form-item>
      </template>
    </n-form>
    <div class="form-actions">
      <n-button @click="showForm = false">{{ t('codeAssets.cancel') }}</n-button>
      <n-button type="primary" :loading="saving" @click="submitForm">
        {{ t('codeAssets.save') }}
      </n-button>
    </div>
  </n-modal>
</template>

<style scoped>
.toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 12px;
}

.row-actions {
  display: flex;
  gap: 4px;
}

.view-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--fg-muted);
}

.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.build-log {
  margin: 0;
  max-height: 320px;
  overflow: auto;
  font-family: inherit;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
