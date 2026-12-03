<script setup lang="ts">
import { computed, h, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NDataTable,
  NModal,
  NPopconfirm,
  NSpin,
  NSwitch,
  NTag,
  useMessage,
  type DataTableColumns,
  type PaginationProps,
} from 'naive-ui'
import {
  listTests,
  deleteTest,
  getTestContent,
  updateTest,
  type TestContent,
  type TestItem,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

const props = defineProps<{ displayId: string; judgeStyle: 'acm' | 'oi' }>()
const emit = defineEmits<{ changed: [] }>()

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

const boolTag = (value: boolean) =>
  h(NTag, { size: 'small', type: value ? 'success' : 'default', bordered: false }, () =>
    value ? '✓' : '—',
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

const viewBox = ref<TestItem | null>(null)
const viewLoading = ref(false)
const viewContent = ref<TestContent | null>(null)

async function openView(row: TestItem) {
  viewBox.value = row
  viewContent.value = null
  viewLoading.value = true
  try {
    viewContent.value = await getTestContent(props.displayId, row.id)
  } catch (err) {
    viewBox.value = null
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    viewLoading.value = false
  }
}

function closeView() {
  viewBox.value = null
  viewContent.value = null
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

function iconButton(icon: () => ReturnType<typeof h>, onClick: () => void) {
  return h(NButton, { size: 'small', quaternary: true, circle: true, onClick }, { icon })
}

function actionsCell(row: TestItem) {
  return h('div', { class: 'row-actions' }, [
    iconButton(eyeIcon, () => openView(row)),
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

const columns = computed<DataTableColumns<TestItem>>(() => {
  const cols: DataTableColumns<TestItem> = [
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
      title: t('tests.verified'),
      key: 'verified',
      width: 90,
      render: (row) => boolTag(row.verified),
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
  <n-data-table
    :columns="columns"
    :data="items"
    :loading="loading"
    :pagination="pagination"
    remote
  />
  <n-modal
    :show="viewBox !== null"
    preset="card"
    style="width: 720px"
    :title="viewBox ? t('tests.viewTitle', { name: viewBox.name }) : ''"
    @update:show="closeView"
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
