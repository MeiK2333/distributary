<script setup lang="ts">
import { computed, defineAsyncComponent, h, onUnmounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NAlert,
  NButton,
  NCollapse,
  NCollapseItem,
  NDataTable,
  NDynamicInput,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NPopconfirm,
  NSelect,
  NSpin,
  NSwitch,
  NTag,
  useMessage,
  type DataTableColumns,
  type PaginationProps,
  type SelectOption,
} from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  getGeneratorCaseInput,
  getGeneratorRun,
  getSolverRun,
  listCodeAssets,
  listTests,
  startGeneratorRun,
  startSolverRun,
  updateCodeAsset,
  type CodeAssetItem,
  type CodeAssetKind,
  type GeneratorCase,
  type GeneratorCaseResult,
  type GeneratorRun,
  type GeneratorRunBrief,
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
}>()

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

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MiB`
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
// 入库前构建失败的编译器日志；展示在表单弹窗里，改完代码再存
const buildLog = ref('')
const form = reactive({
  language: 'python',
  code: '',
  standard: false,
  expected: 'ACCEPTED',
})

const isSolver = computed(() => props.kind === 'solver')
const isGenerator = computed(() => props.kind === 'generator')
// 仅 Generator / Solver 支持执行
const isRunnable = computed(() => isSolver.value || isGenerator.value)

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
  buildLog.value = ''
  showForm.value = true
}

function openEdit(row: CodeAssetItem) {
  editing.value = row
  form.language = row.language
  form.code = row.code
  form.standard = row.standard ?? false
  form.expected = row.expected || 'ACCEPTED'
  buildLog.value = ''
  showForm.value = true
}

// 构建失败时后端的 detail 是 { message, build_log }
function buildLogOf(err: ApiError): string {
  if (err.status !== 400) return ''
  const detail = (err.data as { detail?: unknown } | null)?.detail
  if (typeof detail !== 'object' || detail === null) return ''
  const log = (detail as { build_log?: unknown }).build_log
  return typeof log === 'string' ? log : ''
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
  buildLog.value = ''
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
    await load()
  } catch (err) {
    const log = err instanceof ApiError ? buildLogOf(err) : ''
    if (log) {
      // 构建没过：代码没入库，弹窗保持打开
      buildLog.value = log
      message.error(t('codeAssets.buildFailed'))
    } else {
      message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
    }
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
  } catch (err) {
    row.standard = prev
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

// ---- 执行（仅 generator / solver）：触发、轮询、结果 ----

type Run = SolverRun | GeneratorRun
type RunBrief = SolverRunBrief | GeneratorRunBrief

const runs = ref<Record<number, Run>>({})
const triggering = ref<Record<number, boolean>>({})
const testTotal = ref(0)
const timers = new Map<number, number>()

const isActive = (run: RunBrief | undefined | null) =>
  run?.status === 'pending' || run?.status === 'running'

function stopPoll(id: number) {
  const timer = timers.get(id)
  if (timer !== undefined) {
    window.clearInterval(timer)
    timers.delete(id)
  }
}

onUnmounted(() => timers.forEach((timer) => window.clearInterval(timer)))

// Generator 读的是当前 run（没有 run id），Solver 仍按 run id 读
async function loadRun(id: number, solverRunId?: number): Promise<Run | undefined> {
  try {
    let run: Run
    if (isGenerator.value) {
      run = await getGeneratorRun(props.displayId, id)
    } else if (solverRunId !== undefined) {
      run = await getSolverRun(props.displayId, id, solverRunId)
    } else {
      return undefined
    }
    runs.value[id] = run
    return run
  } catch {
    stopPoll(id)
    return undefined
  }
}

function poll(id: number, solverRunId?: number) {
  stopPoll(id)
  const tick = async () => {
    const run = await loadRun(id, solverRunId)
    if (run && !isActive(run)) {
      stopPoll(id)
    }
  }
  void tick()
  timers.set(id, window.setInterval(tick, 1000))
}

// Solver 用 run id、Generator 用批次号区分是否已缓存
function runKey(run: Run | RunBrief | null | undefined): number | undefined {
  if (!run) return undefined
  return 'batch' in run ? run.batch : run.id
}

// 列表刷新后按 last_run 恢复：仍在活动的继续轮询，已结束的取一次完整结果用于摘要
function syncRuns() {
  if (!isRunnable.value) return
  for (const row of items.value) {
    const brief = row.last_run
    if (runKey(runs.value[row.id]) === runKey(brief)) continue
    delete runs.value[row.id]
    stopPoll(row.id)
    if (!brief) continue
    const solverRunId = 'id' in brief ? brief.id : undefined
    if (isActive(brief)) poll(row.id, solverRunId)
    else void loadRun(row.id, solverRunId)
  }
}

async function startRun(row: CodeAssetItem) {
  triggering.value[row.id] = true
  try {
    if (isGenerator.value) {
      runs.value[row.id] = await startGeneratorRun(props.displayId, row.id, cases.value)
      poll(row.id)
    } else {
      const run = await startSolverRun(props.displayId, row.id)
      runs.value[row.id] = run
      poll(row.id, run.id)
    }
    showRun.value = false
    showResult.value = false
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) message.error(t('codeAssets.runInProgress'))
    else message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    triggering.value[row.id] = false
  }
}

// Generator 先在弹窗里编辑 cases（参数 + seed）再触发
const showRun = ref(false)
const runRow = ref<CodeAssetItem | null>(null)
const cases = ref<GeneratorCase[]>([])

function openRun(row: CodeAssetItem) {
  runRow.value = row
  cases.value = [{ args: '', seed: null }]
  showRun.value = true
}

const createCase = (): GeneratorCase => ({ args: '', seed: null })

const showResult = ref(false)
const resultRow = ref<CodeAssetItem | null>(null)
const resultRun = computed(() => (resultRow.value ? runs.value[resultRow.value.id] : undefined))

function openResult(row: CodeAssetItem) {
  resultRow.value = row
  showResult.value = true
  if (runs.value[row.id]) return
  const brief = row.last_run
  if (brief) void loadRun(row.id, 'id' in brief ? brief.id : undefined)
}

const runOf = (row: CodeAssetItem): RunBrief | Run | undefined =>
  runs.value[row.id] ?? row.last_run ?? undefined

function runStatusText(run: RunBrief | Run): string {
  const results: (SolverTestResult | GeneratorCaseResult)[] = 'results' in run ? run.results : []
  if (run.status === 'pending') return t('codeAssets.runPending')
  if (run.status === 'running') {
    const total = 'cases' in run ? run.cases.length : testTotal.value
    return results.length === 0 && !run.build_status
      ? t('codeAssets.runBuilding')
      : t('codeAssets.runRunning', { done: results.length, total })
  }
  if (run.status === 'error') return t('codeAssets.runError')
  if (run.build_status === 'COMPILE_ERROR') return t('codeAssets.runBuildFailed')
  // Solver 看是否符合预期，Generator 看是否成功生成
  const passed = results.filter((r) =>
    'matched' in r ? r.matched : r.verdict === 'ACCEPTED',
  ).length
  return `${run.ok ? '✓' : '✗'} ${passed}/${results.length}`
}

function runStatusType(run: RunBrief | Run): 'info' | 'success' | 'error' {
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

// Generator 每个 case 一行：seed / 参数 / 判定 / 用时 / 内存 / 输入大小
const caseColumns = computed<DataTableColumns<GeneratorCaseResult>>(() => [
  { title: t('codeAssets.genSeed'), key: 'seed', width: 120 },
  { title: t('codeAssets.genArgs'), key: 'args', minWidth: 120, ellipsis: { tooltip: true } },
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
    title: t('codeAssets.inSize'),
    key: 'in_size',
    width: 100,
    render: (row) => formatSize(row.in_size),
  },
  {
    title: t('codeAssets.actions'),
    key: 'actions',
    width: 70,
    // 只有成功生成的 case 有输入可看
    render: (row) =>
      row.verdict === 'ACCEPTED' ? iconButton(eyeIcon, () => void openInput(row.index)) : '—',
  },
])

// ---- 查看某个 case 生成的输入 ----

const showInput = ref(false)
const inputLoading = ref(false)
const inputText = ref('')

async function openInput(index: number) {
  const generatorId = resultRow.value?.id
  if (generatorId === undefined) return
  inputText.value = ''
  inputLoading.value = true
  showInput.value = true
  try {
    inputText.value = (await getGeneratorCaseInput(props.displayId, generatorId, index)).input
  } catch (err) {
    showInput.value = false
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    inputLoading.value = false
  }
}

// ---- 删除 ----

const deleting = ref(false)

async function remove(row: CodeAssetItem) {
  deleting.value = true
  try {
    await deleteCodeAsset(props.displayId, props.kind, row.id)
    message.success(t('codeAssets.deleted'))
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
  // 执行仅 Generator / Solver 有意义，放在最前
  if (isRunnable.value) {
    const running = triggering.value[row.id] || isActive(runOf(row))
    buttons.push(
      iconButton(
        playIcon,
        () => (isGenerator.value ? openRun(row) : void startRun(row)),
        undefined,
        running,
      ),
    )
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
    )
  }
  if (isRunnable.value) {
    common.push({
      title: t('codeAssets.runStatus'),
      key: 'last_run',
      width: 130,
      render: statusCell,
    })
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
        :columns="isGenerator ? caseColumns : resultColumns"
        :data="resultRun.results"
        size="small"
      />
    </template>
  </n-modal>
  <n-modal
    v-model:show="showRun"
    preset="card"
    style="width: min(720px, 92vw)"
    :title="t('codeAssets.runGenerator')"
  >
    <n-dynamic-input v-model:value="cases" :on-create="createCase" :min="1" :max="100">
      <template #default="{ value }">
        <div class="case-row">
          <n-input v-model:value="value.args" :placeholder="t('codeAssets.genArgs')" />
          <n-input-number
            v-model:value="value.seed"
            :min="0"
            :max="2147483647"
            :placeholder="t('codeAssets.genSeed')"
            style="width: 220px"
          />
        </div>
      </template>
    </n-dynamic-input>
    <div class="form-actions">
      <n-button @click="showRun = false">{{ t('codeAssets.cancel') }}</n-button>
      <n-button
        type="primary"
        :loading="runRow ? triggering[runRow.id] : false"
        @click="runRow && startRun(runRow)"
      >
        {{ t('codeAssets.runStart') }}
      </n-button>
    </div>
  </n-modal>
  <n-modal
    v-model:show="showInput"
    preset="card"
    style="width: 720px"
    :title="t('codeAssets.viewInput')"
  >
    <n-spin v-if="inputLoading" size="large" style="display: block; margin: 32px 0" />
    <pre v-else class="build-log">{{ inputText }}</pre>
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
    <n-alert
      v-if="buildLog"
      type="error"
      :bordered="false"
      :title="t('codeAssets.buildFailed')"
      style="margin-bottom: 12px"
    >
      <pre class="build-log">{{ buildLog }}</pre>
    </n-alert>
    <div class="form-actions">
      <n-button @click="showForm = false">{{ t('codeAssets.cancel') }}</n-button>
      <n-button type="primary" :loading="saving" @click="submitForm">
        {{ saving ? t('codeAssets.building') : t('codeAssets.save') }}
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

.case-row {
  display: flex;
  gap: 8px;
  width: 100%;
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
