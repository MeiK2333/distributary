<script setup lang="ts">
import { computed, h, reactive, ref, watch } from 'vue'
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
  NSpin,
  NSwitch,
  useMessage,
  type DataTableColumns,
  type PaginationProps,
} from 'naive-ui'
import {
  listTests,
  createTest,
  deleteTest,
  getTestContent,
  updateTest,
  type TestContent,
  type TestItem,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

const props = defineProps<{
  displayId: string
  judgeStyle: 'acm' | 'oi'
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

// 显隐与数据分开：关闭只收起 showView，离场动画期间标题和内容仍在；数据在动画结束后再清
const showView = ref(false)
const viewBox = ref<TestItem | null>(null)
const viewLoading = ref(false)
const viewContent = ref<TestContent | null>(null)

async function openView(row: TestItem) {
  viewBox.value = row
  viewContent.value = null
  viewLoading.value = true
  showView.value = true
  try {
    viewContent.value = await getTestContent(props.displayId, row.id)
    viewLoading.value = false
  } catch (err) {
    // 转圈保持到离场动画结束，避免卡片先塌成空白
    showView.value = false
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

function clearView() {
  viewBox.value = null
  viewContent.value = null
  viewLoading.value = false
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

const eyeIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z' }),
    h('circle', { cx: 12, cy: 12, r: 3 }),
  ])

const trashIcon = () =>
  h('svg', iconProps, [h('path', { d: 'M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6' })])

const playIcon = () => h('svg', iconProps, [h('path', { d: 'M7 4l13 8-13 8z' })])

const editIcon = () =>
  h('svg', iconProps, [
    h('path', { d: 'M4 20h4L19 9l-4-4L4 16v4z' }),
    h('path', { d: 'M13.5 6.5l4 4' }),
  ])

function iconButton(icon: () => ReturnType<typeof h>, onClick: () => void) {
  return h(NButton, { size: 'small', quaternary: true, circle: true, onClick }, { icon })
}

function actionsCell(row: TestItem) {
  const buttons = [iconButton(playIcon, () => undefined)]
  // 仅网页编辑来源的测试点支持编辑
  if (row.source === 'manual') {
    buttons.push(iconButton(editIcon, () => openEdit(row)))
  }
  buttons.push(iconButton(eyeIcon, () => openView(row)))
  return h('div', { class: 'row-actions' }, [
    ...buttons,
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

// 网页编辑弹窗（新增 / 编辑共用）
const showForm = ref(false)
const editing = ref<TestItem | null>(null)
const saving = ref(false)
const form = reactive({ name: '', input: '', output: '' })

function openCreate() {
  editing.value = null
  form.name = ''
  form.input = ''
  form.output = ''
  showForm.value = true
}

// 编辑：先取内容回填，成功后再弹窗
async function openEdit(row: TestItem) {
  editing.value = row
  try {
    const content = await getTestContent(props.displayId, row.id)
    form.name = row.name
    form.input = content.input
    form.output = content.output
    showForm.value = true
  } catch (err) {
    editing.value = null
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

async function submitForm() {
  if (!form.name.trim()) {
    message.error(t('tests.nameRequired'))
    return
  }
  saving.value = true
  try {
    if (editing.value) {
      await updateTest(props.displayId, editing.value.id, { ...form })
      message.success(t('tests.updated'))
    } else {
      await createTest(props.displayId, { ...form })
      message.success(t('tests.created'))
    }
    showForm.value = false
    await load()
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    saving.value = false
  }
}

// 勋章列的绿色对勾（占位实现，后续按状态替换）
const badgeCell = () =>
  h(
    'svg',
    { viewBox: '0 0 24 24', width: 16, height: 16, style: 'display: block; color: #18a058' },
    () => [
      h('path', {
        d: 'M20 6L9 17l-5-5',
        fill: 'none',
        stroke: 'currentColor',
        'stroke-width': '3',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      }),
    ],
  )

const columns = computed<DataTableColumns<TestItem>>(() => {
  const cols: DataTableColumns<TestItem> = [
    // 勋章列：无表头，仅占位
    { title: '', key: 'badge', width: 40, render: badgeCell },
    { title: t('tests.name'), key: 'name', width: 160, ellipsis: { tooltip: true } },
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
    {
      title: t('tests.sample'),
      key: 'sample',
      width: 90,
      render: (row) => flagSwitch(row, 'sample'),
    },
    {
      title: t('tests.pretest'),
      key: 'pretest',
      width: 90,
      render: (row) => flagSwitch(row, 'pretest'),
    },
    {
      title: t('tests.actions'),
      key: 'actions',
      width: 110,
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
    :title="editing ? t('tests.editTitle', { name: editing.name }) : t('tests.addWebEdit')"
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
        {{ editing ? t('tests.save') : t('tests.create') }}
      </n-button>
    </div>
  </n-modal>
  <n-modal
    v-model:show="showView"
    preset="card"
    style="width: 720px"
    :title="viewBox ? t('tests.viewTitle', { name: viewBox.name }) : ''"
    @after-leave="clearView"
  >
    <n-spin v-if="viewLoading" size="large" style="display: block; margin: 32px 0" />
    <div v-else-if="viewContent" class="view-table">
      <div class="view-cell">
        <div class="view-cell-header">
          <span>{{ t('problem.inputFormat') }}</span>
          <CopyButton :text="viewContent.input" />
        </div>
        <pre class="view-content">{{ viewContent.input }}</pre>
      </div>
      <div class="view-cell">
        <div class="view-cell-header">
          <span>{{ t('problem.outputFormat') }}</span>
          <CopyButton :text="viewContent.output" />
        </div>
        <pre class="view-content">{{ viewContent.output }}</pre>
      </div>
    </div>
  </n-modal>
</template>

<style scoped>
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

.view-table {
  display: flex;
  border: 1px solid var(--border);
  border-radius: 4px;
  overflow: hidden;
}

.view-cell {
  flex: 1;
  min-width: 0;
}

.view-cell + .view-cell {
  border-left: 1px solid var(--border);
}

.view-cell-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 8px 4px 12px;
  font-size: 13px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
}

.view-content {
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
