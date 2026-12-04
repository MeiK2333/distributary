<script setup lang="ts">
import { computed, defineAsyncComponent, h, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Eta } from 'eta'
import {
  NAlert,
  NButton,
  NDataTable,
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
} from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  deleteGeneratorRun,
  getGeneratorCaseInput,
  getGeneratorRun,
  getValidatorRun,
  listCodeAssets,
  listGeneratorRuns,
  listTests,
  startGeneratorRun,
  startValidatorRun,
  updateCodeAsset,
  type CodeAssetItem,
  type CodeAssetKind,
  type GeneratorCaseInput,
  type GeneratorRun,
  type GeneratorRunBrief,
  type TestItem,
  type ValidatorRun,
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
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`
}

function errorMessage(err: unknown): string {
  return err instanceof ApiError ? err.message : t('problems.errFallback')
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
})

const isSolver = computed(() => props.kind === 'solver')
const isGenerator = computed(() => props.kind === 'generator')
const isValidator = computed(() => props.kind === 'validator')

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
  buildLog.value = ''
  showForm.value = true
}

function openEdit(row: CodeAssetItem) {
  editing.value = row
  form.language = row.language
  form.code = row.code
  form.standard = row.standard ?? false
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
  saving.value = true
  buildLog.value = ''
  const payload = isSolver.value
    ? { language: form.language, code: form.code, standard: form.standard }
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

// ---- 删除 ----

const deleting = ref(false)

async function remove(row: CodeAssetItem) {
  deleting.value = true
  try {
    await deleteCodeAsset(props.displayId, props.kind, row.id)
    delete runsByGenerator.value[row.id]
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
  label?: string,
) {
  return h(
    NButton,
    {
      size: 'small',
      quaternary: true,
      circle: true,
      type,
      title: label,
      'aria-label': label,
      onClick,
    },
    { icon },
  )
}

function actionsCell(row: CodeAssetItem) {
  return h('div', { class: 'row-actions' }, [
    ...(isGenerator.value
      ? [iconButton(playIcon, () => openRun(row), undefined, t('codeAssets.run'))]
      : []),
    ...(isValidator.value
      ? [iconButton(playIcon, () => openValidate(row), undefined, t('codeAssets.validate'))]
      : []),
    iconButton(eyeIcon, () => openView(row)),
    iconButton(editIcon, () => openEdit(row)),
    h(
      NPopconfirm,
      { onPositiveClick: () => remove(row) },
      {
        trigger: () => iconButton(trashIcon, () => undefined, 'error'),
        default: () => t('codeAssets.deleteConfirm'),
      },
    ),
  ])
}

// ---- 执行（仅 generator）：同步提交，结果在弹窗里展示；历史结果从本地目录读 ----

const showRun = ref(false)
const runTarget = ref<CodeAssetItem | null>(null)
// 命令行模板：变量直接可用（no = 组号），渲染结果可在表格里逐行改
const defaultArgs = '--case=<%= no %>'
const defaultCount = 3
const runForm = reactive({ args: defaultArgs })
// NInputNumber 清空时给 null
const count = ref<number | null>(defaultCount)
// 命令行不做 HTML 转义
const eta = new Eta({ autoEscape: false, useWith: true })

interface RunGroup {
  index: number
  args: string
}

// 每组的命令行由上面的模板渲染（可用变量 no = 组号），渲染结果可在表格里逐行改
const runGroups = ref<RunGroup[]>([])
const templateError = ref('')

function resetGroups() {
  let error = ''
  runGroups.value = Array.from({ length: count.value ?? 0 }, (_, i) => {
    let args = ''
    try {
      args = eta.renderString(runForm.args, { no: i + 1 }).trim()
    } catch (err) {
      // 模板语法错误或引用了未定义的变量：命令行留空，错误显示在表单下方
      error = err instanceof Error ? err.message : String(err)
    }
    return { index: i + 1, args }
  })
  templateError.value = error
}

watch(() => [runForm.args, count.value], resetGroups)

const runColumns = computed<DataTableColumns<RunGroup>>(() => [
  { title: t('codeAssets.groupIndex'), key: 'index', width: 70 },
  {
    title: t('codeAssets.commandLine'),
    key: 'args',
    render: (row) =>
      h(NInput, {
        value: row.args,
        size: 'small',
        onUpdateValue: (value: string) => {
          row.args = value
        },
      }),
  },
])

const generating = ref(false)
const runError = ref('')

// 生成结果（仅 generator）：嵌在表格每一行的展开区里，展开时按需加载
interface GeneratorRunRow extends GeneratorRunBrief {
  generatorId: number
}

const expandedRowKeys = ref<number[]>([])
const runsByGenerator = ref<Record<number, GeneratorRunRow[]>>({})
const runsLoading = ref<Record<number, boolean>>({})

// 结果弹窗与输入预览；generator id 单独记一份，run 弹窗关掉后预览仍可用
const showResult = ref(false)
const resultRun = ref<GeneratorRun | null>(null)
const resultGeneratorId = ref<number | null>(null)
const showInput = ref(false)
const inputLoading = ref(false)
const inputBox = ref<GeneratorCaseInput | null>(null)

let pollTimer: number | undefined

function stopPolling() {
  if (pollTimer !== undefined) {
    window.clearTimeout(pollTimer)
    pollTimer = undefined
  }
}

onBeforeUnmount(stopPolling)
watch(showRun, (show) => {
  if (!show) stopPolling()
})

async function loadRuns(generatorId: number) {
  runsLoading.value[generatorId] = true
  try {
    const items = await listGeneratorRuns(props.displayId, generatorId)
    runsByGenerator.value[generatorId] = items.map((item) => ({ ...item, generatorId }))
  } catch (err) {
    message.error(errorMessage(err))
  } finally {
    runsLoading.value[generatorId] = false
  }
}

function onExpandedRowKeysChange(keys: Array<string | number>) {
  const previous = new Set(expandedRowKeys.value)
  expandedRowKeys.value = keys.map(Number)
  for (const id of expandedRowKeys.value) {
    if (!previous.has(id) && !(id in runsByGenerator.value)) void loadRuns(id)
  }
}

// 展开区里的生成结果表格
function renderRunsExpand(row: CodeAssetItem) {
  return h(NDataTable, {
    size: 'small',
    columns: runsColumns.value,
    data: runsByGenerator.value[row.id] ?? [],
    loading: !!runsLoading.value[row.id],
    rowKey: (run: GeneratorRunRow) => run.run_id,
    maxHeight: 240,
  })
}

function openRun(row: CodeAssetItem) {
  runTarget.value = row
  runForm.args = defaultArgs
  count.value = defaultCount
  resetGroups()
  runError.value = ''
  showRun.value = true
}

function openResult(generatorId: number, run: GeneratorRun) {
  resultGeneratorId.value = generatorId
  resultRun.value = run
  showResult.value = true
}

function clearResult() {
  resultRun.value = null
  resultGeneratorId.value = null
}

async function generate() {
  const target = runTarget.value
  if (!target || generating.value) return
  generating.value = true
  runError.value = ''
  stopPolling()
  try {
    const run = await startGeneratorRun(props.displayId, target.id, {
      cases: runGroups.value.map((group) => ({ args: group.args })),
    })
    openResult(target.id, run)
    await loadRuns(target.id)
  } catch (err) {
    const runId = err instanceof ApiError ? timedOutRunId(err) : null
    if (err instanceof ApiError && err.status === 504 && runId) {
      // 后端等超时，任务仍在跑：改为轮询本地目录
      runError.value = t('codeAssets.runTimeout')
      pollRun(target.id, runId)
    } else {
      runError.value = errorMessage(err)
    }
  } finally {
    generating.value = false
  }
}

// 504 的 detail 是 { message, run_id }
function timedOutRunId(err: ApiError): string | null {
  const detail = (err.data as { detail?: unknown } | null)?.detail
  if (typeof detail !== 'object' || detail === null) return null
  const runId = (detail as { run_id?: unknown }).run_id
  return typeof runId === 'string' ? runId : null
}

function pollRun(generatorId: number, runId: string) {
  stopPolling()
  const deadline = Date.now() + 5 * 60 * 1000
  const tick = async () => {
    try {
      const run = await getGeneratorRun(props.displayId, generatorId, runId)
      if (run.status !== 'incomplete') {
        runError.value = ''
        openResult(generatorId, run)
        await loadRuns(generatorId)
        return
      }
      await loadRuns(generatorId)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        runError.value = errorMessage(err)
        return
      }
      // 其它失败（网络抖动等）等下一次轮询
    }
    if (Date.now() < deadline) {
      pollTimer = window.setTimeout(tick, 2000)
    } else {
      runError.value = t('codeAssets.pollTimeout')
    }
  }
  pollTimer = window.setTimeout(tick, 2000)
}

async function viewRun(row: GeneratorRunRow) {
  try {
    openResult(row.generatorId, await getGeneratorRun(props.displayId, row.generatorId, row.run_id))
  } catch (err) {
    message.error(errorMessage(err))
  }
}

async function removeRun(row: GeneratorRunRow) {
  try {
    await deleteGeneratorRun(props.displayId, row.generatorId, row.run_id)
    if (resultRun.value?.run_id === row.run_id) {
      clearResult()
      showResult.value = false
    }
    message.success(t('codeAssets.deleted'))
    await loadRuns(row.generatorId)
  } catch (err) {
    message.error(errorMessage(err))
  }
}

async function openInput(index: number) {
  const generatorId = resultGeneratorId.value
  const run = resultRun.value
  if (generatorId === null || !run) return
  inputBox.value = null
  inputLoading.value = true
  showInput.value = true
  try {
    inputBox.value = await getGeneratorCaseInput(props.displayId, generatorId, run.run_id, index)
  } catch (err) {
    showInput.value = false
    message.error(errorMessage(err))
  } finally {
    inputLoading.value = false
  }
}

// 已落盘的组（目录里有的）才可预览；未完成的 run 只有文件、没有判定
interface ResultRow {
  index: number
  args: string
  verdict: string | null
  timeMs: number
  size: number
  stderr: string
  available: boolean
}

const resultRows = computed<ResultRow[]>(() => {
  const run = resultRun.value
  if (!run) return []
  const sizes = new Map(run.files.map((file) => [file.index, file.size]))
  if (run.cases.length === 0) {
    return run.files.map((file) => ({
      index: file.index,
      args: '',
      verdict: null,
      timeMs: 0,
      size: file.size,
      stderr: '',
      available: true,
    }))
  }
  return run.cases.map((item) => ({
    index: item.index,
    args: item.args,
    verdict: item.verdict,
    timeMs: item.time_ms,
    size: sizes.get(item.index) ?? item.in_size,
    stderr: item.stderr || item.message,
    available: sizes.has(item.index),
  }))
})

const resultColumns = computed<DataTableColumns<ResultRow>>(() => [
  { title: t('codeAssets.groupIndex'), key: 'index', width: 70 },
  { title: t('codeAssets.commandLine'), key: 'args', ellipsis: { tooltip: true } },
  {
    title: t('codeAssets.verdict'),
    key: 'verdict',
    width: 110,
    render: (row) =>
      row.verdict
        ? h(
            NTag,
            {
              size: 'small',
              bordered: false,
              type: row.verdict === 'ACCEPTED' ? 'success' : 'error',
            },
            () => row.verdict,
          )
        : '—',
  },
  {
    title: t('codeAssets.timeMs'),
    key: 'timeMs',
    width: 90,
    render: (row) => (row.verdict ? `${row.timeMs} ms` : '—'),
  },
  { title: t('codeAssets.size'), key: 'size', width: 100, render: (row) => formatSize(row.size) },
  { title: t('codeAssets.stderr'), key: 'stderr', ellipsis: { tooltip: true } },
  {
    title: t('codeAssets.actions'),
    key: 'actions',
    width: 70,
    render: (row) =>
      row.available
        ? iconButton(eyeIcon, () => openInput(row.index), undefined, t('codeAssets.preview'))
        : null,
  },
])

const runsColumns = computed<DataTableColumns<GeneratorRunRow>>(() => [
  {
    title: t('codeAssets.runTime'),
    key: 'mtime',
    width: 170,
    render: (row) => formatTime(row.mtime),
  },
  {
    title: t('codeAssets.runStatus'),
    key: 'completed',
    width: 90,
    render: (row) =>
      h(
        NTag,
        { size: 'small', bordered: false, type: row.completed ? 'success' : 'default' },
        () => (row.completed ? t('codeAssets.completed') : t('codeAssets.incomplete')),
      ),
  },
  { title: t('codeAssets.caseCount'), key: 'files', width: 80, render: (row) => row.files.length },
  {
    title: t('codeAssets.totalSize'),
    key: 'total_bytes',
    width: 100,
    render: (row) => formatSize(row.total_bytes),
  },
  {
    title: t('codeAssets.actions'),
    key: 'actions',
    width: 130,
    render: (row) =>
      h('div', { class: 'row-actions' }, [
        iconButton(eyeIcon, () => viewRun(row), undefined, t('codeAssets.view')),
        h(
          NPopconfirm,
          { onPositiveClick: () => removeRun(row) },
          {
            trigger: () =>
              iconButton(trashIcon, () => undefined, 'error', t('codeAssets.deleteRun')),
            default: () => t('codeAssets.deleteRunConfirm'),
          },
        ),
      ]),
  },
])

// ---- 执行（仅 validator）：弹窗列出该题全部 tests，点「执行」逐个校验 ----
// 结果只落在 run 目录里供 504 后轮询，不留历史：关掉弹窗就丢弃

const VALIDATE_POLL_MS = 30 * 60 * 1000

const showValidate = ref(false)
const validateTarget = ref<CodeAssetItem | null>(null)
const validateTests = ref<TestItem[]>([])
const testsLoading = ref(false)
const validating = ref(false)
const validatePolling = ref(false)
const validateError = ref('')
const validateRun = ref<ValidatorRun | null>(null)
let validateTimer: number | undefined

function stopValidatePolling() {
  if (validateTimer !== undefined) {
    window.clearTimeout(validateTimer)
    validateTimer = undefined
  }
  validatePolling.value = false
}

onBeforeUnmount(stopValidatePolling)
watch(showValidate, (show) => {
  if (!show) stopValidatePolling()
})

// tests 接口按页返回（page_size ≤ 100），循环取满
async function loadAllTests() {
  testsLoading.value = true
  try {
    const all: TestItem[] = []
    let page = 1
    for (;;) {
      const data = await listTests(props.displayId, page, 100)
      all.push(...data.items)
      if (all.length >= data.total || data.items.length === 0) break
      page++
    }
    validateTests.value = all
  } catch (err) {
    message.error(errorMessage(err))
  } finally {
    testsLoading.value = false
  }
}

function openValidate(row: CodeAssetItem) {
  validateTarget.value = row
  validateTests.value = []
  validateRun.value = null
  validateError.value = ''
  showValidate.value = true
  void loadAllTests()
}

function clearValidate() {
  stopValidatePolling()
  validateTarget.value = null
  validateTests.value = []
  validateRun.value = null
  validateError.value = ''
}

async function validate() {
  const target = validateTarget.value
  if (!target || validating.value || validatePolling.value) return
  validating.value = true
  validateError.value = ''
  validateRun.value = null
  try {
    validateRun.value = await startValidatorRun(props.displayId, target.id, {
      test_ids: validateTests.value.map((test) => test.id),
    })
  } catch (err) {
    const runId = err instanceof ApiError ? timedOutRunId(err) : null
    if (err instanceof ApiError && err.status === 504 && runId) {
      // 后端等超时，任务仍在跑：改为轮询本地目录
      validateError.value = t('codeAssets.validateTimeout')
      pollValidate(target.id, runId)
    } else {
      validateError.value = errorMessage(err)
    }
  } finally {
    validating.value = false
  }
}

function pollValidate(validatorId: number, runId: string) {
  stopValidatePolling()
  validatePolling.value = true
  const deadline = Date.now() + VALIDATE_POLL_MS
  const tick = async () => {
    try {
      const run = await getValidatorRun(props.displayId, validatorId, runId)
      if (run.status !== 'incomplete') {
        stopValidatePolling()
        validateError.value = ''
        validateRun.value = run
        return
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        stopValidatePolling()
        validateError.value = errorMessage(err)
        return
      }
      // 其它失败（网络抖动等）等下一次轮询
    }
    if (Date.now() < deadline) {
      validateTimer = window.setTimeout(tick, 2000)
    } else {
      stopValidatePolling()
      validateError.value = t('codeAssets.validatePollTimeout')
    }
  }
  validateTimer = window.setTimeout(tick, 2000)
}

// 执行后按 test_id 把结果合进列表；没校验到的行（如执行期间被删的测试点）保持空白
interface ValidateRow extends TestItem {
  verdict: string | null
  timeMs: number
  info: string
}

const validateRows = computed<ValidateRow[]>(() => {
  const cases = new Map((validateRun.value?.cases ?? []).map((item) => [item.test_id, item]))
  return validateTests.value.map((test) => {
    const item = cases.get(test.id)
    return {
      ...test,
      verdict: item?.verdict ?? null,
      timeMs: item?.time_ms ?? 0,
      info: item ? [item.message, item.stderr].filter(Boolean).join('\n') : '',
    }
  })
})

const validateSummary = computed(() => {
  const cases = validateRun.value?.cases
  if (!cases || cases.length === 0) return null
  const valid = cases.filter((item) => item.verdict === 'ACCEPTED').length
  const invalid = cases.filter((item) => item.verdict === 'WRONG_ANSWER').length
  return { total: cases.length, valid, invalid, broken: cases.length - valid - invalid }
})

const boolTag = (value: boolean) =>
  h(NTag, { size: 'small', type: value ? 'success' : 'default', bordered: false }, () =>
    value ? '✓' : '—',
  )

function verdictCell(row: ValidateRow) {
  if (row.verdict === 'ACCEPTED') {
    return h(NTag, { size: 'small', bordered: false, type: 'success' }, () => t('codeAssets.valid'))
  }
  if (row.verdict === 'WRONG_ANSWER') {
    return h(NTag, { size: 'small', bordered: false, type: 'error' }, () => t('codeAssets.invalid'))
  }
  if (row.verdict === null) return '—'
  // 崩溃 / 超限 / 环境问题：是 validator 自身的问题，不是数据不合法
  return h(
    NTag,
    { size: 'small', bordered: false, type: 'warning' },
    () => `${t('codeAssets.validatorError')} · ${row.verdict}`,
  )
}

const validateColumns = computed<DataTableColumns<ValidateRow>>(() => [
  { title: t('tests.name'), key: 'name', width: 120, ellipsis: { tooltip: true } },
  {
    title: t('tests.inSize'),
    key: 'in_size',
    width: 90,
    render: (row) => formatSize(row.in_size),
  },
  { title: t('tests.sample'), key: 'sample', width: 60, render: (row) => boolTag(row.sample) },
  { title: t('tests.pretest'), key: 'pretest', width: 60, render: (row) => boolTag(row.pretest) },
  {
    title: t('codeAssets.verdict'),
    key: 'verdict',
    width: 160,
    render: verdictCell,
  },
  {
    title: t('codeAssets.timeMs'),
    key: 'timeMs',
    width: 80,
    render: (row) => (row.verdict === null ? '—' : `${row.timeMs} ms`),
  },
  {
    title: t('codeAssets.validateInfo'),
    key: 'info',
    render: (row) => h('div', { class: 'validate-info' }, row.info),
  },
])

const columns = computed<DataTableColumns<CodeAssetItem>>(() => {
  const common: DataTableColumns<CodeAssetItem> = [
    {
      title: t('codeAssets.language'),
      key: 'language',
      width: 110,
      render: (row) => languageLabel(row.language),
    },
  ]
  if (isGenerator.value) {
    // 展开区：这条 generator 的生成结果
    common.unshift({ type: 'expand', width: 40, renderExpand: renderRunsExpand })
  }
  if (isSolver.value) {
    common.push({
      title: t('codeAssets.standard'),
      key: 'standard',
      width: 90,
      render: (row) =>
        h(NSwitch, {
          value: row.standard ?? false,
          size: 'small',
          onUpdateValue: (value: boolean) => updateField(row, 'standard', value),
        }),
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
      width: isGenerator.value || isValidator.value ? 160 : 130,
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
    :row-key="(row: CodeAssetItem) => row.id"
    :expanded-row-keys="expandedRowKeys"
    @update:expanded-row-keys="onExpandedRowKeysChange"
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
      <n-form-item v-if="isSolver" :label="t('codeAssets.standard')">
        <n-switch v-model:value="form.standard" />
      </n-form-item>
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
  <n-modal
    v-model:show="showRun"
    preset="card"
    style="width: 720px"
    :title="
      runTarget
        ? t('codeAssets.runTitle', {
            id: runTarget.id,
            language: languageLabel(runTarget.language),
          })
        : ''
    "
    @after-leave="runTarget = null"
  >
    <n-form label-placement="top">
      <div class="run-row">
        <n-form-item :label="t('codeAssets.cmdArgs')">
          <n-input v-model:value="runForm.args" />
        </n-form-item>
        <n-form-item :label="t('codeAssets.groupCount')">
          <n-input-number v-model:value="count" :min="1" :max="100" style="width: 90px" />
        </n-form-item>
      </div>
    </n-form>
    <n-alert v-if="templateError" type="error" :bordered="false" style="margin-bottom: 12px">
      {{ templateError }}
    </n-alert>
    <n-data-table :columns="runColumns" :data="runGroups" size="small" :max-height="240" />
    <div class="form-actions" style="margin-top: 12px">
      <n-button type="primary" :loading="generating" @click="generate">
        {{ generating ? t('codeAssets.generating') : t('codeAssets.generate') }}
      </n-button>
    </div>
    <n-alert v-if="runError" type="warning" :bordered="false" style="margin-top: 12px">
      {{ runError }}
    </n-alert>
  </n-modal>
  <n-modal
    v-model:show="showResult"
    preset="card"
    style="width: min(960px, 92vw)"
    :title="resultRun ? t('codeAssets.resultTitle', { id: resultRun.run_id.slice(0, 8) }) : ''"
    @after-leave="clearResult"
  >
    <template v-if="resultRun">
      <n-alert v-if="resultRun.error" type="error" :bordered="false" style="margin-bottom: 12px">
        {{ resultRun.error }}
      </n-alert>
      <n-alert
        v-if="resultRun.build.log"
        type="error"
        :bordered="false"
        :title="t('codeAssets.runBuildFailed')"
        style="margin-bottom: 12px"
      >
        <pre class="build-log">{{ resultRun.build.log }}</pre>
      </n-alert>
      <div class="view-meta">
        <span>{{ t(`codeAssets.runStatus_${resultRun.status}`) }}</span>
        <span v-if="resultRun.finished_at">{{ formatTime(resultRun.finished_at) }}</span>
        <span>{{ formatSize(resultRun.total_bytes) }}</span>
      </div>
      <n-data-table :columns="resultColumns" :data="resultRows" size="small" :max-height="420" />
    </template>
  </n-modal>
  <n-modal
    v-model:show="showInput"
    preset="card"
    style="width: 720px"
    :title="t('codeAssets.inputTitle')"
    @after-leave="inputBox = null"
  >
    <n-spin v-if="inputLoading" size="large" style="display: block; margin: 32px 0" />
    <template v-else-if="inputBox">
      <n-alert v-if="inputBox.truncated" type="info" :bordered="false" style="margin-bottom: 12px">
        {{ t('codeAssets.inputTruncated', { size: formatSize(inputBox.size) }) }}
      </n-alert>
      <pre class="view-content">{{ inputBox.input }}</pre>
    </template>
  </n-modal>
  <n-modal
    v-model:show="showValidate"
    preset="card"
    style="width: min(960px, 92vw)"
    :title="
      validateTarget
        ? t('codeAssets.validateTitle', {
            id: validateTarget.id,
            language: languageLabel(validateTarget.language),
          })
        : ''
    "
    @after-leave="clearValidate"
  >
    <n-alert v-if="validateRun?.error" type="error" :bordered="false" style="margin-bottom: 12px">
      {{ validateRun.error }}
    </n-alert>
    <n-alert
      v-if="validateRun?.build.log"
      type="error"
      :bordered="false"
      :title="t('codeAssets.runBuildFailed')"
      style="margin-bottom: 12px"
    >
      <pre class="build-log">{{ validateRun.build.log }}</pre>
    </n-alert>
    <n-alert
      v-if="validateSummary"
      :type="validateSummary.invalid + validateSummary.broken === 0 ? 'success' : 'warning'"
      :bordered="false"
      style="margin-bottom: 12px"
    >
      {{ t('codeAssets.validateSummary', validateSummary) }}
    </n-alert>
    <n-alert
      v-if="!testsLoading && validateTests.length === 0"
      type="info"
      :bordered="false"
      style="margin-bottom: 12px"
    >
      {{ t('codeAssets.validateNoTests') }}
    </n-alert>
    <n-data-table
      :columns="validateColumns"
      :data="validateRows"
      :loading="testsLoading"
      size="small"
      :max-height="420"
      :row-key="(row: ValidateRow) => row.id"
    />
    <div class="form-actions" style="margin-top: 12px">
      <n-button
        type="primary"
        :loading="validating"
        :disabled="validatePolling || testsLoading || validateTests.length === 0"
        @click="validate"
      >
        {{
          validating || validatePolling ? t('codeAssets.validating') : t('codeAssets.validateRun')
        }}
      </n-button>
    </div>
    <n-alert v-if="validateError" type="warning" :bordered="false" style="margin-top: 12px">
      {{ validateError }}
    </n-alert>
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

.run-row {
  display: flex;
  gap: 16px;
}

.run-row > :first-child {
  flex: 1;
}

.view-content {
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 4px;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 420px;
  overflow: auto;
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

.validate-info {
  max-height: 6em;
  overflow: auto;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
