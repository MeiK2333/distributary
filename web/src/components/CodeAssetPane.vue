<script setup lang="ts">
import { computed, defineAsyncComponent, h, reactive, ref, watch } from 'vue'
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
  NSwitch,
  useMessage,
  type DataTableColumns,
  type PaginationProps,
} from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  listCodeAssets,
  updateCodeAsset,
  type CodeAssetItem,
  type CodeAssetKind,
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

// ---- 执行（仅 generator）：目前只有前端弹窗，生成按钮不接后端 ----

const showRun = ref(false)
const runTarget = ref<CodeAssetItem | null>(null)
const defaultArgs = '--case=<%= no %>'
const defaultCount = 3
const runForm = reactive({ prefix: 'data', args: defaultArgs })
// NInputNumber 清空时给 null
const count = ref<number | null>(defaultCount)
// 命令行模板：变量直接可用（no = 组号），命令行不做 HTML 转义
const eta = new Eta({ autoEscape: false, useWith: true })

interface RunGroup {
  index: number
  name: string
  args: string
}

function openRun(row: CodeAssetItem) {
  runTarget.value = row
  runForm.prefix = 'data'
  runForm.args = defaultArgs
  count.value = defaultCount
  resetGroups()
  showRun.value = true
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
    return { index: i + 1, name: `${runForm.prefix}${i + 1}`, args }
  })
  templateError.value = error
}

watch(() => [runForm.prefix, runForm.args, count.value], resetGroups)

const runColumns = computed<DataTableColumns<RunGroup>>(() => [
  { title: t('codeAssets.groupIndex'), key: 'index', width: 70 },
  { title: t('codeAssets.testName'), key: 'name', width: 200, ellipsis: { tooltip: true } },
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

function generate() {
  if (!runForm.prefix.trim()) {
    message.error(t('codeAssets.prefixRequired'))
    return
  }
  message.info(t('codeAssets.runTodo'))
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
      width: isGenerator.value ? 160 : 130,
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
        <n-form-item :label="t('codeAssets.testPrefix')" required>
          <n-input v-model:value="runForm.prefix" :maxlength="64" />
        </n-form-item>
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
    <n-data-table :columns="runColumns" :data="runGroups" size="small" :max-height="360" />
    <div class="form-actions" style="margin-top: 12px">
      <n-button type="primary" @click="generate">{{ t('codeAssets.generate') }}</n-button>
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

.run-row {
  display: flex;
  gap: 16px;
}

.run-row > :nth-child(2) {
  flex: 1;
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
