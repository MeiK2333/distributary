<script setup lang="ts">
import { computed, h, onUnmounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NDataTable,
  NForm,
  NFormItem,
  NInput,
  NModal,
  NPopconfirm,
  NPopselect,
  NSwitch,
  NTooltip,
  useMessage,
  useThemeVars,
  type DataTableColumns,
  type PaginationProps,
} from 'naive-ui'
import {
  listTests,
  createTest,
  deleteTest,
  updateTest,
  executeTest,
  executeAllTests,
  getTestBatchRun,
  getSingleCodeAsset,
  getReadiness,
  type TestItem,
  type JudgeMode,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { apiErrorMessage } from '@/utils/errorMessage'
import { streamSse } from '@/api/sse'
import { useAuthModalStore } from '@/stores/authModal'
import TestContentModal from '@/components/TestContentModal.vue'
import TestDiagnosticsModal from '@/components/TestDiagnosticsModal.vue'
import GeneratorRunModal from '@/components/GeneratorRunModal.vue'
import TestUploadModal from '@/components/TestUploadModal.vue'
import type { CodeAssetItem } from '@/api/problems'

const props = defineProps<{
  displayId: string
  judgeStyle: 'acm' | 'oi'
  mode: JudgeMode
}>()
const emit = defineEmits<{ changed: []; goto: [tab: string] }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const items = ref<TestItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MiB`
}

async function load() {
  if (!props.displayId) return
  loading.value = true
  try {
    const data = await listTests(props.displayId, page.value, pageSize.value)
    items.value = data.items
    total.value = data.total
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
  } finally {
    loading.value = false
  }
}

watch(() => [props.displayId, page.value] as const, load, { immediate: true })

// 登录框关闭（含登录成功）后若已持有 token，则重新加载列表
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

// 切换 sample / pretest：先让 switch 更新，请求失败后回滚并报错；
// 请求进行中禁用该 switch，避免连点造成乱序提交（后写覆盖先写）
const pendingFlags = ref<Set<string>>(new Set())

function flagKey(row: TestItem, field: 'sample' | 'pretest'): string {
  return `${row.id}:${field}`
}

async function toggleFlag(row: TestItem, field: 'sample' | 'pretest', value: boolean) {
  const key = flagKey(row, field)
  pendingFlags.value = new Set(pendingFlags.value).add(key)
  const prev = row[field]
  row[field] = value
  try {
    Object.assign(row, await updateTest(props.displayId, row.id, { [field]: value }))
    // sample 标记变化会影响概览的 Samples 展示，通知父组件刷新
    if (field === 'sample') emit('changed')
  } catch (err) {
    row[field] = prev
    message.error(apiErrorMessage(err, t))
  } finally {
    const next = new Set(pendingFlags.value)
    next.delete(key)
    pendingFlags.value = next
  }
}

const flagSwitch = (row: TestItem, field: 'sample' | 'pretest') =>
  h(NSwitch, {
    value: row[field],
    size: 'small',
    disabled: pendingFlags.value.has(flagKey(row, field)),
    onUpdateValue: (value: boolean) => toggleFlag(row, field, value),
  })

// ---- 查看数据 ----

const showView = ref(false)
const viewBox = ref<TestItem | null>(null)

function openView(row: TestItem) {
  viewBox.value = row
  showView.value = true
}

// 数据保存后刷新列表，并通知父组件（样例内容变化会影响概览的 Samples）
function onSaved() {
  load()
  emit('changed')
}

// ---- 诊断输出 ----

const showDiag = ref(false)
const diagBox = ref<TestItem | null>(null)

function openDiag(row: TestItem) {
  diagBox.value = row
  showDiag.value = true
}

// ---- 删除 ----

const deleting = ref(false)

async function remove(row: TestItem) {
  deleting.value = true
  try {
    await deleteTest(props.displayId, row.id)
    message.success(t('tests.deleted'))
    emit('changed')
    await load()
  } catch (err) {
    message.error(apiErrorMessage(err, t))
  } finally {
    deleting.value = false
  }
}

// 图标按钮的 svg 内容（不引第三方图标库，与 App.vue 的内联 svg 风格一致）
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

const trashIcon = () =>
  h('svg', iconProps, [h('path', { d: 'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6' })])

const playIcon = () => h('svg', iconProps, [h('path', { d: 'M7 4l13 8-13 8z' })])

const terminalIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M4 5h16v14H4zM7 9l3 3-3 3M12 15h5' }),
  ])

// ---- 执行按钮的前置条件：Validator / 标程 Solver /（SPJ 时）Checker 均需编译通过 ----
// 就绪状态来自单个 readiness 聚合接口；generator 资产本身另取（弹窗需要它的 id）。
// 404 表示该资源还不存在，属预期；接口失败时按钮禁用并给出原因

const validatorOk = ref(false)
const solverOk = ref(false)
const checkerOk = ref(false)
const readinessFailed = ref(false)
// Generator 的存在与编译状态单独记：不存在时走「跳转 tab」而不是禁用
const generatorAsset = ref<CodeAssetItem | null>(null)

async function fetchAsset(
  kind: 'generator' | 'validator' | 'checker',
): Promise<CodeAssetItem | null> {
  try {
    return await getSingleCodeAsset(props.displayId, kind)
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null
    throw err
  }
}

async function loadReadiness() {
  if (!props.displayId) return
  try {
    const [generator, readiness] = await Promise.all([
      fetchAsset('generator'),
      getReadiness(props.displayId),
    ])
    generatorAsset.value = generator
    validatorOk.value = readiness.validator
    checkerOk.value = readiness.checker
    solverOk.value = readiness.solver
    readinessFailed.value = false
  } catch {
    // 接口失败：按钮保持禁用，原因展示在 tooltip 里，不静默
    generatorAsset.value = null
    validatorOk.value = false
    checkerOk.value = false
    solverOk.value = false
    readinessFailed.value = true
  }
}

const runDisabledReason = computed<string | null>(() => {
  if (readinessFailed.value) return t('problems.errFallback')
  // validator 可缺：缺失（或未编译）时跳过校验阶段，时间线上用黄色标记
  if (!solverOk.value) return t('tests.noStandardSolver')
  if (props.mode === 'special' && !checkerOk.value) return t('tests.noChecker')
  return null
})

// Generator 生成的门槛：validator 不要求（缺失时跳过校验阶段）
const genDisabledReason = computed<string | null>(() => {
  if (readinessFailed.value) return t('problems.errFallback')
  if (generatorAsset.value === null) return t('tests.genNoGenerator')
  if (!generatorAsset.value.compiled) return t('tests.genNotCompiled')
  if (!solverOk.value) return t('tests.noStandardSolver')
  if (props.mode === 'special' && !checkerOk.value) return t('tests.noChecker')
  return null
})

watch(() => props.displayId, loadReadiness, { immediate: true })

// ---- 执行：提交时后端把该行六个执行字段全部置 NULL（NULL = 未执行），之后 worker 每步写一个结论；
// 前端轮询列表，按字段值 + 短路语义判断流程结束，不依赖时间戳 ----

const runningIds = ref<Set<number>>(new Set())
const EXECUTE_TIMEOUT_MS = 5 * 60 * 1000
let pollTimer: ReturnType<typeof setInterval> | null = null
// SSE 订阅的取消句柄；建立失败时回退到旧轮询
let subscribeAbort: AbortController | null = null

// 流程是否已结束：走到的每一步都有结论（非 NULL），短路步之后的不要求；
// validator 未配置时跳过校验节点，从 solved 开始判定
function pipelineDone(row: TestItem): boolean {
  if (!validatorOk.value) {
    if (row.solved === null) return false
    if (!row.solved) return true
    return row.checked !== null
  }
  if (row.validated === null) return false
  if (!row.validated) return true
  if (row.solved === null) return false
  if (!row.solved) return true
  return row.checked !== null
}

// 不触发表格 loading 的静默刷新，供轮询使用
async function silentLoad() {
  if (!props.displayId) return
  try {
    const data = await listTests(props.displayId, page.value, pageSize.value)
    items.value = data.items
    total.value = data.total
  } catch {
    // 轮询期间的偶发失败不提示，等下一轮
  }
}

function stopPolling() {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function stopSubscription() {
  if (subscribeAbort !== null) {
    subscribeAbort.abort()
    subscribeAbort = null
  }
}

// 降级路径：SSE 不可用时按旧方式每 2s 静默刷新列表
const EXECUTE_POLL_MS_FALLBACK = 2000

function startPolling(testId: number) {
  const startedAt = Date.now()
  stopPolling()
  pollTimer = setInterval(() => {
    void silentLoad().then(() => {
      const row = items.value.find((item) => item.id === testId)
      // 行不在了（被删或翻页）：停止等待
      if (!row) {
        runningIds.value.delete(testId)
        stopPolling()
        return
      }
      if (pipelineDone(row)) {
        runningIds.value.delete(testId)
        stopPolling()
        message.success(t('tests.executed'))
      } else if (Date.now() - startedAt > EXECUTE_TIMEOUT_MS) {
        runningIds.value.delete(testId)
        stopPolling()
        message.error(t('tests.executeTimeout'))
      }
    })
  }, EXECUTE_POLL_MS_FALLBACK)
}

// 订阅单行执行进度的 SSE 流：snapshot / progress / done 都按子集字段合并进行对象，
// 按 pipelineDone 语义判定结束；超时或行被删时 abort
function startSubscription(testId: number) {
  const controller = new AbortController()
  subscribeAbort = controller
  let finished = false
  let timer: number | undefined

  const finish = (after?: () => void) => {
    if (finished) return
    finished = true
    if (timer !== undefined) {
      window.clearTimeout(timer)
      timer = undefined
    }
    controller.abort()
    if (subscribeAbort === controller) subscribeAbort = null
    runningIds.value.delete(testId)
    // 重新赋值触发 Set 的响应式更新
    runningIds.value = new Set(runningIds.value)
    after?.()
  }

  const handleEvent = (_event: string, data: unknown) => {
    const row = items.value.find((item) => item.id === testId)
    if (row && typeof data === 'object' && data !== null) Object.assign(row, data)
    // 行不在了（被删或翻页）：停止等待（与旧轮询同语义）
    if (!row) {
      finish()
      return
    }
    if (pipelineDone(row)) {
      finish(() => message.success(t('tests.executed')))
    }
  }

  // 超时兜底：SSE 事件不来也能触发
  timer = window.setTimeout(() => {
    finish(() => message.error(t('tests.executeTimeout')))
  }, EXECUTE_TIMEOUT_MS)

  void (async () => {
    try {
      await streamSse(`/api/problems/${props.displayId}/tests/${testId}/events`, handleEvent, {
        signal: controller.signal,
      })
      // 流已正常关闭但流程尚未判定结束（如错过 done）：回退到轮询兜底
      if (!finished) {
        if (timer !== undefined) {
          window.clearTimeout(timer)
          timer = undefined
        }
        if (subscribeAbort === controller) subscribeAbort = null
        startPolling(testId)
      }
    } catch {
      if (controller.signal.aborted || finished) return
      // SSE 建立失败（非正常关闭）：回退到旧的列表轮询
      if (timer !== undefined) {
        window.clearTimeout(timer)
        timer = undefined
      }
      if (subscribeAbort === controller) subscribeAbort = null
      startPolling(testId)
    }
  })()
}

async function runTest(row: TestItem) {
  if (runningIds.value.has(row.id)) return
  try {
    await executeTest(props.displayId, row.id)
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
    return
  }
  runningIds.value.add(row.id)
  // 与后端行为一致：提交成功后立即在本地重置该行的执行字段，timeline 马上进入「执行中」状态，
  // 不等下一次轮询
  row.validated = null
  row.validator_id = null
  row.solved = null
  row.solver_id = null
  row.checked = null
  row.checker_id = null
  // 重新赋值触发 Set 的响应式更新
  runningIds.value = new Set(runningIds.value)
  startSubscription(row.id)
}

// ---- 全部执行：一次提交该题全部测试点，后端串行分阶段跑，前端订阅批量 SSE 按行合并 ----

const batchRunning = ref(false)
const BATCH_TIMEOUT_MS = 30 * 60 * 1000
const BATCH_POLL_MS_FALLBACK = 2000
let batchAbort: AbortController | null = null
let batchTimer: ReturnType<typeof setTimeout> | null = null
let batchPoll: ReturnType<typeof setInterval> | null = null

function resetRow(row: TestItem) {
  row.validated = null
  row.validator_id = null
  row.solved = null
  row.solver_id = null
  row.checked = null
  row.checker_id = null
}

function stopBatchTimers() {
  if (batchTimer !== null) {
    clearTimeout(batchTimer)
    batchTimer = null
  }
  if (batchPoll !== null) {
    clearInterval(batchPoll)
    batchPoll = null
  }
}

function finishBatch(after?: () => void) {
  if (!batchRunning.value) return
  batchRunning.value = false
  stopBatchTimers()
  if (batchAbort !== null) {
    batchAbort.abort()
    batchAbort = null
  }
  runningIds.value.clear()
  runningIds.value = new Set(runningIds.value)
  // 行结论以库为准：结束（或降级轮询确认终态）后静默刷新一次
  void silentLoad()
  after?.()
}

// 降级路径：批量 SSE 不可用时轮询批次终态 + 静默刷新列表
function startBatchPolling(runId: string) {
  batchPoll = setInterval(() => {
    void (async () => {
      try {
        const result = await getTestBatchRun(props.displayId, runId)
        if (result.status !== 'incomplete') {
          finishBatch(() => reportBatchResult(result.status, result.error))
        }
      } catch {
        // 轮询期间的偶发失败不提示，等下一轮
      }
    })()
  }, BATCH_POLL_MS_FALLBACK)
}

function reportBatchResult(status: string, error: string) {
  if (status === 'ok') {
    message.success(t('tests.batchDone'))
  } else if (status === 'failed') {
    message.error(error || t('tests.batchFailed'))
  } else {
    message.error(error || t('problems.errFallback'))
  }
}

function startBatchSubscription(runId: string) {
  const controller = new AbortController()
  batchAbort = controller
  let finished = false

  const finish = (after?: () => void) => {
    if (finished) return
    finished = true
    finishBatch(after)
  }

  // 事件里的 fields 与 tests 表字段同名，按 test_id 合并进对应行
  const mergeRow = (testId: number, fields: Record<string, unknown>) => {
    const row = items.value.find((item) => item.id === testId)
    if (row && typeof fields === 'object' && fields !== null) {
      Object.assign(row, fields)
    }
  }

  const handleEvent = (event: string, data: unknown) => {
    if (typeof data !== 'object' || data === null) return
    const payload = data as Record<string, unknown>
    if (event === 'snapshot' && Array.isArray(payload.tests)) {
      for (const item of payload.tests) {
        const row = item as Record<string, unknown>
        if (typeof row.test_id === 'number') mergeRow(row.test_id, row)
      }
      return
    }
    if (
      event === 'progress' &&
      typeof payload.test_id === 'number' &&
      typeof payload.fields === 'object' &&
      payload.fields !== null
    ) {
      mergeRow(payload.test_id, payload.fields as Record<string, unknown>)
      return
    }
    if (event === 'done') {
      finish(() => reportBatchResult(String(payload.status ?? ''), String(payload.error ?? '')))
    }
  }

  batchTimer = setTimeout(() => {
    finish(() => message.error(t('tests.batchTimeout')))
  }, BATCH_TIMEOUT_MS)

  void (async () => {
    try {
      await streamSse(
        `/api/problems/${props.displayId}/tests/execute-all/${runId}/events`,
        handleEvent,
        { signal: controller.signal },
      )
      // 流正常关闭但还没判定终态（如错过 done）：回退到轮询兜底
      if (!finished) {
        if (batchTimer !== null) {
          clearTimeout(batchTimer)
          batchTimer = null
        }
        if (batchAbort === controller) batchAbort = null
        startBatchPolling(runId)
      }
    } catch {
      if (controller.signal.aborted || finished) return
      if (batchTimer !== null) {
        clearTimeout(batchTimer)
        batchTimer = null
      }
      if (batchAbort === controller) batchAbort = null
      startBatchPolling(runId)
    }
  })()
}

async function runAll() {
  if (batchRunning.value || runningIds.value.size > 0) return
  try {
    const result = await executeAllTests(props.displayId)
    batchRunning.value = true
    const ids = new Set(result.test_ids)
    for (const row of items.value) {
      if (ids.has(row.id)) resetRow(row)
    }
    runningIds.value = ids
    startBatchSubscription(result.run_id)
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
  }
}

// 组件销毁时停掉订阅与轮询
onUnmounted(() => {
  stopSubscription()
  stopPolling()
  batchRunning.value = false
  stopBatchTimers()
  if (batchAbort !== null) {
    batchAbort.abort()
    batchAbort = null
  }
})

function actionsCell(row: TestItem) {
  const reason = runDisabledReason.value
  const running = runningIds.value.has(row.id)
  const runButton = h(
    NButton,
    {
      size: 'small',
      quaternary: true,
      circle: true,
      loading: running,
      disabled: reason !== null,
      onClick: () => undefined,
    },
    { icon: playIcon },
  )
  // 禁用按钮不触发 hover 事件，外面包一层 span 让 Tooltip 生效
  const run = reason
    ? h(
        NTooltip,
        {},
        {
          trigger: () => h('span', { style: 'display: inline-flex' }, runButton),
          default: () => reason,
        },
      )
    : h(
        NPopconfirm,
        { onPositiveClick: () => runTest(row) },
        {
          trigger: () => runButton,
          default: () => t('tests.runConfirm'),
        },
      )
  return h('div', { class: 'row-actions' }, [
    run,
    h(
      NTooltip,
      {},
      {
        trigger: () =>
          h(
            NButton,
            {
              size: 'small',
              quaternary: true,
              circle: true,
              onClick: () => openDiag(row),
            },
            { icon: terminalIcon },
          ),
        default: () => t('tests.diagnosticsTitle', { name: row.name }),
      },
    ),
    h(
      NPopconfirm,
      { onPositiveClick: () => remove(row) },
      {
        trigger: () =>
          h(
            NButton,
            {
              size: 'small',
              quaternary: true,
              circle: true,
              type: 'error',
              onClick: () => undefined,
            },
            { icon: trashIcon },
          ),
        default: () => t('tests.deleteConfirm'),
      },
    ),
  ])
}

// ---- Generator 生成：未配置 Generator 时跳转 tab，配置了则弹出生成模态框 ----

const showGenRun = ref(false)

function onGeneratorSaved() {
  load()
  emit('changed')
}

// ---- 文件上传：按文件名自动配对 .in / .ans ----

const showUpload = ref(false)

function onUploadSaved() {
  load()
  emit('changed')
}

// ---- 新增测试点 ----

const addOptions = computed(() => [
  { label: t('tests.addWebEdit'), value: 'web' },
  { label: t('tests.addUpload'), value: 'upload' },
  { label: t('tests.addGenerator'), value: 'generator' },
])

function onAddSelect(key: string | number) {
  if (key === 'web') {
    openCreate()
  } else if (key === 'upload') {
    showUpload.value = true
  } else if (key === 'generator') {
    if (generatorAsset.value === null) {
      // 没配 Generator：跳去 Generator tab，与历史行为一致
      emit('goto', 'generator')
    } else if (genDisabledReason.value !== null) {
      message.warning(genDisabledReason.value)
    } else {
      showGenRun.value = true
    }
  }
}

// 新增测试点弹窗
const showForm = ref(false)
const saving = ref(false)
const form = reactive({ name: '', input: '', output: '' })

function openCreate() {
  form.name = ''
  form.input = ''
  form.output = ''
  showForm.value = true
}

async function submitForm() {
  if (!form.name.trim()) {
    message.error(t('tests.nameRequired'))
    return
  }
  saving.value = true
  try {
    await createTest(props.displayId, { ...form })
    message.success(t('tests.created'))
    showForm.value = false
    await load()
  } catch (err) {
    message.error(apiErrorMessage(err, t))
  } finally {
    saving.value = false
  }
}

// 最左列：横向执行 timeline，节点 Validator → Solver → Checker（标准赛制的 Checker 是内置比对，同样有结论）。
// 节点颜色：灰 = NULL 未执行，绿 = 通过，红 = 未通过；悬停显示「节点名 + 状态」。
// 不用 NTimeline：它的盒子模型带内容区与固定 margin，塞进紧凑表格单元格无法居中、Tooltip 也对不准圆点。
const themeVars = useThemeVars()

const timelineCell = (row: TestItem) => {
  const nodes: { label: string; value: boolean | null }[] = [
    { label: t('problem.tab_validator'), value: row.validated },
    { label: t('problem.tab_solver'), value: row.solved },
    { label: t('problem.tab_checker'), value: row.checked },
  ]
  const statusOf = (value: boolean | null) =>
    value === null
      ? t('tests.stagePending')
      : value
        ? t('tests.stagePassed')
        : t('tests.stageFailed')
  const colorOf = (value: boolean | null) =>
    value === null
      ? themeVars.value.dividerColor
      : value
        ? themeVars.value.successColor
        : themeVars.value.errorColor
  // validator 未配置时该节点固定黄色 = 跳过（后端会跳过校验阶段，validated 保持 NULL）
  const validatorSkipped = !validatorOk.value
  const colorAt = (index: number, value: boolean | null) =>
    index === 0 && validatorSkipped ? themeVars.value.warningColor : colorOf(value)
  const statusAt = (index: number, value: boolean | null) =>
    index === 0 && validatorSkipped ? t('tests.validatorSkipped') : statusOf(value)
  // 正在执行的节点 = 第一个还是 NULL 的步骤；仅当该行有执行在跑时才闪烁；
  // validator 被跳过时它不算「待执行」，从求解节点开始闪烁
  const running = runningIds.value.has(row.id) && nodes.some((node) => node.value === null)
  const isRunning = (index: number) => {
    if (!running) return false
    if (index === 0 && validatorSkipped) return false
    const node = nodes[index]
    if (node === undefined || node.value !== null) return false
    const prev = index > 0 ? nodes[index - 1] : undefined
    return prev === undefined || prev.value !== null || (index === 1 && validatorSkipped)
  }
  return h(
    'div',
    { style: { display: 'flex', alignItems: 'center', width: '100%' } },
    nodes.map((node, index) => {
      const runningNow = isRunning(index)
      const dot = h(
        NTooltip,
        {},
        {
          trigger: () =>
            h('span', {
              class: runningNow ? 'tests-pane-stage-dot-running' : undefined,
              style: {
                width: '10px',
                height: '10px',
                borderRadius: '50%',
                display: 'block',
                flexShrink: '0',
                backgroundColor: runningNow
                  ? themeVars.value.warningColor
                  : colorAt(index, node.value),
              },
            }),
          default: () =>
            `${node.label}：${runningNow ? t('tests.stageRunning') : statusAt(index, node.value)}`,
        },
      )
      const line =
        index > 0
          ? h('span', {
              style: {
                flex: '1',
                height: '2px',
                minWidth: '12px',
                backgroundColor: themeVars.value.dividerColor,
              },
            })
          : null
      return h(
        'div',
        { style: { display: 'flex', alignItems: 'center', flex: index > 0 ? '1' : '0' } },
        [line, dot],
      )
    }),
  )
}

const columns = computed<DataTableColumns<TestItem>>(() => {
  const cols: DataTableColumns<TestItem> = [
    // 最左列：执行 timeline，无表头
    { title: '', key: 'badge', width: 120, render: timelineCell },
    {
      title: t('tests.sample'),
      key: 'sample',
      width: 72,
      render: (row) => flagSwitch(row, 'sample'),
    },
    {
      title: t('tests.pretest'),
      key: 'pretest',
      width: 72,
      render: (row) => flagSwitch(row, 'pretest'),
    },
    {
      title: t('tests.name'),
      key: 'name',
      width: 160,
      ellipsis: { tooltip: true },
      render: (row) =>
        h(
          'div',
          {
            class: 'name-cell',
            style: { display: 'flex', alignItems: 'center', gap: '2px', minWidth: '0' },
          },
          [
            h(
              'span',
              {
                style: {
                  flex: '1',
                  minWidth: '0',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  color: themeVars.value.successColor,
                  cursor: 'pointer',
                },
                title: row.name,
                onClick: () => openView(row),
              },
              row.name,
            ),
          ],
        ),
    },
    {
      title: t('tests.inSize'),
      key: 'in_size',
      width: 100,
      render: (row) => formatSize(row.in_size),
    },
    {
      title: t('tests.ansSize'),
      key: 'ans_size',
      width: 100,
      render: (row) => formatSize(row.ans_size),
    },
  ]
  // OI 赛制才有分值概念，ACM 不展示
  if (props.judgeStyle === 'oi') {
    cols.push({ title: t('tests.score'), key: 'score', width: 80 })
  }
  cols.push(
    {
      title: t('tests.source'),
      key: 'source',
      width: 100,
      render: (row) => t(`tests.source_${row.source}`),
    },
    // 占满剩余空间的空列
    { title: '', key: 'spacer' },
    {
      title: t('tests.actions'),
      key: 'actions',
      width: 150,
      render: actionsCell,
    },
  )
  return cols
})

// name 列带 ellipsis 会把 tableLayout 固定为 fixed，窄屏时不设 scroll-x 就无法横向滚动
const scrollX = computed(() =>
  columns.value.reduce((sum, col) => sum + ((col as { width?: number }).width ?? 0), 0),
)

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
    <n-popselect :options="addOptions" trigger="click" @update:value="onAddSelect">
      <n-button type="primary" size="small">{{ t('tests.add') }}</n-button>
    </n-popselect>
    <n-tooltip
      v-if="runDisabledReason !== null || runningIds.size > 0"
      :disabled="runDisabledReason === null"
    >
      <template #trigger>
        <span style="display: inline-flex">
          <n-button size="small" :loading="batchRunning" disabled>
            {{ t('tests.runAll') }}
          </n-button>
        </span>
      </template>
      {{ runDisabledReason ?? t('tests.runAllBusy') }}
    </n-tooltip>
    <n-popconfirm v-else @positive-click="runAll">
      <template #trigger>
        <n-button size="small" :loading="batchRunning">{{ t('tests.runAll') }}</n-button>
      </template>
      {{ t('tests.runAllConfirm') }}
    </n-popconfirm>
  </div>
  <n-data-table
    :columns="columns"
    :data="items"
    :loading="loading"
    :pagination="pagination"
    :scroll-x="scrollX"
    remote
  />
  <n-modal
    v-model:show="showForm"
    preset="card"
    style="width: 640px"
    :title="t('tests.addWebEdit')"
  >
    <n-form label-placement="top">
      <n-form-item :label="t('tests.name')" required>
        <n-input v-model:value="form.name" :maxlength="128" />
      </n-form-item>
      <n-form-item :label="t('problem.inputFormat')">
        <n-input v-model:value="form.input" type="textarea" :rows="8" />
      </n-form-item>
      <n-form-item :label="t('problem.outputFormat')">
        <n-input v-model:value="form.output" type="textarea" :rows="8" />
      </n-form-item>
    </n-form>
    <div class="create-actions">
      <n-button @click="showForm = false">{{ t('tests.cancel') }}</n-button>
      <n-button type="primary" :loading="saving" @click="submitForm">
        {{ t('tests.create') }}
      </n-button>
    </div>
  </n-modal>
  <test-content-modal
    v-model:show="showView"
    :display-id="displayId"
    :test="viewBox"
    @saved="onSaved"
  />
  <test-diagnostics-modal
    v-model:show="showDiag"
    :display-id="displayId"
    :test="diagBox"
  />
  <test-upload-modal v-model:show="showUpload" :display-id="displayId" @saved="onUploadSaved" />
  <generator-run-modal
    v-if="generatorAsset !== null"
    v-model:show="showGenRun"
    :display-id="displayId"
    :generator="generatorAsset"
    @saved="onGeneratorSaved"
  />
</template>

<style scoped>
.name-cell :first-child {
  /* 链接占满剩余宽度，ellipsis 生效 */
  overflow: hidden;
}

.toolbar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.create-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.row-actions {
  display: flex;
  gap: 4px;
}
</style>

<!-- 非 scoped：timeline 节点由 naive-ui 表格渲染，拿不到本组件的 scoped 属性 -->
<style>
@keyframes tests-pane-stage-jump {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-4px);
  }
}

.tests-pane-stage-dot-running {
  animation: tests-pane-stage-jump 0.8s ease-in-out infinite;
}
</style>
