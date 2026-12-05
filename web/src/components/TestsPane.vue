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
  getSingleCodeAsset,
  listCodeAssets,
  type TestItem,
  type JudgeMode,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import TestContentModal from '@/components/TestContentModal.vue'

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
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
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

// 切换 sample / pretest：先让 switch 更新，请求失败后回滚并报错
async function toggleFlag(row: TestItem, field: 'sample' | 'pretest', value: boolean) {
  const prev = row[field]
  row[field] = value
  try {
    Object.assign(row, await updateTest(props.displayId, row.id, { [field]: value }))
    // sample 标记变化会影响概览的 Samples 展示，通知父组件刷新
    if (field === 'sample') emit('changed')
  } catch (err) {
    row[field] = prev
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

const flagSwitch = (row: TestItem, field: 'sample' | 'pretest') =>
  h(NSwitch, {
    value: row[field],
    size: 'small',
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
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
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

// ---- 执行按钮的前置条件：Validator / 标程 Solver /（SPJ 时）Checker 均需编译通过 ----
// 404 表示该资源还不存在，属预期；其余错误静默降级为禁用

const validatorOk = ref(false)
const solverOk = ref(false)
const checkerOk = ref(false)

async function fetchSingle(kind: 'validator' | 'checker'): Promise<boolean> {
  try {
    const asset = await getSingleCodeAsset(props.displayId, kind)
    return asset.compiled
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return false
    throw err
  }
}

async function hasCompiledStandardSolver(): Promise<boolean> {
  // 列表接口按页返回（page_size ≤ 100），循环取满
  const pageSize = 100
  for (let pageCount = 1; ; pageCount++) {
    const data = await listCodeAssets(props.displayId, 'solver', pageCount, pageSize)
    if (data.items.some((item) => item.compiled && item.standard)) return true
    if (data.items.length >= data.total) return false
  }
}

async function loadReadiness() {
  if (!props.displayId) return
  try {
    const [validator, checker, solver] = await Promise.all([
      fetchSingle('validator'),
      fetchSingle('checker'),
      hasCompiledStandardSolver(),
    ])
    validatorOk.value = validator
    checkerOk.value = checker
    solverOk.value = solver
  } catch {
    // 拉取失败时保持全部 false（按钮禁用），不阻断列表本身
  }
}

const runDisabledReason = computed<string | null>(() => {
  if (!validatorOk.value) return t('tests.noValidator')
  if (!solverOk.value) return t('tests.noStandardSolver')
  if (props.mode === 'special' && !checkerOk.value) return t('tests.noChecker')
  return null
})

watch(() => props.displayId, loadReadiness, { immediate: true })

// ---- 执行：提交任务后轮询列表，直到该行 validated / solved / checked 发生变化 ----

const runningIds = ref<Set<number>>(new Set())
const EXECUTE_POLL_MS = 2000
const EXECUTE_TIMEOUT_MS = 5 * 60 * 1000
let pollTimer: ReturnType<typeof setInterval> | null = null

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

function startPolling(testId: number, before: string) {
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
      const after = row.updated_at
      if (after !== before) {
        runningIds.value.delete(testId)
        stopPolling()
        message.success(t('tests.executed'))
      } else if (Date.now() - startedAt > EXECUTE_TIMEOUT_MS) {
        runningIds.value.delete(testId)
        stopPolling()
        message.error(t('tests.executeTimeout'))
      }
    })
  }, EXECUTE_POLL_MS)
}

async function runTest(row: TestItem) {
  if (runningIds.value.has(row.id)) return
  // 用 updated_at 判断任务完成：结论可能与提交前相同（如重跑已通过的行），比对字段会永远等不到变化
  const before = row.updated_at
  try {
    await executeTest(props.displayId, row.id)
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
    return
  }
  runningIds.value.add(row.id)
  // 重新赋值触发 Set 的响应式更新
  runningIds.value = new Set(runningIds.value)
  startPolling(row.id, before)
}

// 组件销毁时停掉轮询
onUnmounted(stopPolling)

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
      onClick: () => runTest(row),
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
    : runButton
  return h('div', { class: 'row-actions' }, [
    run,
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
    // zip 上传尚未实现
    message.info(t('tests.uploadTodo'))
  } else if (key === 'generator') {
    emit('goto', 'generator')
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
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    saving.value = false
  }
}

// 勋章列：validated 为空表示数据未经过校验（警告黄）；校验失败（错误红）由 validator 执行流程写入
const themeVars = useThemeVars()
const badgeCell = (row: TestItem) => {
  if (row.validator_id == null) {
    return h(
      NTooltip,
      {},
      {
        trigger: () => badgeIcon(themeVars.value.warningColor),
        default: () => t('tests.unverified'),
      },
    )
  }
  if (!row.validated) {
    return h(
      NTooltip,
      {},
      {
        trigger: () => badgeFailIcon(themeVars.value.errorColor),
        default: () => t('tests.validateFailed'),
      },
    )
  }
  return h(
    NTooltip,
    {},
    {
      trigger: () => badgeOkIcon(themeVars.value.successColor),
      default: () => t('tests.validated'),
    },
  )
}

// 警告图标（感叹号圆圈）
const badgeIcon = (color: string) =>
  h(
    'svg',
    {
      viewBox: '0 0 1024 1024',
      width: 16,
      height: 16,
      style: 'display: block;',
    },
    () => [
      h('path', {
        d: 'M12.8 512c0 275.2512 223.9488 499.2 499.2 499.2s499.2-223.9488 499.2-499.2a502.1184 502.1184 0 0 0-282.88-449.9968 38.4 38.4 0 1 0-33.28 69.2224A424.96 424.96 0 0 1 934.4 512c0 232.9088-189.4912 422.4-422.4 422.4S89.6 744.9088 89.6 512 279.0912 89.6 512 89.6a38.4 38.4 0 0 0 0-76.8C236.7488 12.8 12.8 236.7488 12.8 512z',
        fill: color,
      }),
      h('path', {
        d: 'M512 750.3872m-51.2 0a51.2 51.2 0 1 0 102.4 0 51.2 51.2 0 1 0-102.4 0Z',
        fill: color,
      }),
      h('path', {
        d: 'M512 568.0128a38.4 38.4 0 0 0 38.4-38.4v-307.2a38.4 38.4 0 0 0-76.8 0v307.2c0 21.1968 17.2032 38.4 38.4 38.4z',
        fill: color,
      }),
    ],
  )

// 失败图标（描边圆圈 + 加粗叉号）
const badgeFailIcon = (color: string) =>
  h(
    'svg',
    {
      viewBox: '0 0 1024 1024',
      width: 16,
      height: 16,
      style: 'display: block;',
    },
    () => [
      h('circle', {
        cx: 512,
        cy: 512,
        r: 440,
        fill: 'none',
        stroke: color,
        'stroke-width': 72,
      }),
      h('line', {
        x1: 335,
        y1: 335,
        x2: 689,
        y2: 689,
        stroke: color,
        'stroke-width': 110,
        'stroke-linecap': 'round',
      }),
      h('line', {
        x1: 689,
        y1: 335,
        x2: 335,
        y2: 689,
        stroke: color,
        'stroke-width': 110,
        'stroke-linecap': 'round',
      }),
    ],
  )

// 通过图标（描边圆圈 + 加粗对勾）
const badgeOkIcon = (color: string) =>
  h(
    'svg',
    {
      viewBox: '0 0 1024 1024',
      width: 16,
      height: 16,
      style: 'display: block;',
    },
    () => [
      h('circle', {
        cx: 512,
        cy: 512,
        r: 440,
        fill: 'none',
        stroke: color,
        'stroke-width': 72,
      }),
      h('path', {
        d: 'M310 535 L460 685 L720 370',
        fill: 'none',
        stroke: color,
        'stroke-width': 110,
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      }),
    ],
  )

const columns = computed<DataTableColumns<TestItem>>(() => {
  const cols: DataTableColumns<TestItem> = [
    // 勋章列：无表头，仅占位
    { title: '', key: 'badge', width: 40, render: badgeCell },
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
                  color: '#18a058',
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
      width: 120,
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
</template>

<style scoped>
.name-cell :first-child {
  /* 链接占满剩余宽度，ellipsis 生效 */
  overflow: hidden;
}

.toolbar {
  display: flex;
  justify-content: flex-end;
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
