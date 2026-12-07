<script setup lang="ts">
import { computed, h, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NForm,
  NFormItem,
  NInput,
  NModal,
  NPopconfirm,
  NSpace,
  NA,
  NDataTable,
  NTooltip,
  useMessage,
  type DataTableColumns,
  type FormInst,
  type FormRules,
  type PaginationProps,
} from 'naive-ui'
import { useRouter } from 'vue-router'
import { createProblem, deleteProblem, listProblems, type ProblemBrief } from '@/api/problems'
import { ApiError, getToken } from '@/api/request'
import { apiErrorMessage } from '@/utils/errorMessage'
import { useAuthModalStore } from '@/stores/authModal'
import { useThemeVars } from 'naive-ui'

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()
const router = useRouter()
// 图标颜色跟随 naive-ui 主题（亮 / 暗色切换时同步）
const themeVars = useThemeVars()

const items = ref<ProblemBrief[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const data = await listProblems(page.value, pageSize.value)
    // 越界页（删除或换页码后超出范围）：后端返回空页，自动回第一页重查
    if (data.items.length === 0 && data.total > 0 && page.value > 1) {
      page.value = 1
      return
    }
    items.value = data.items
    total.value = data.total
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      // 未登录：唤起登录框，登录成功后自动重载
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
  } finally {
    loading.value = false
  }
}

watch(page, load, { immediate: true })

// 登录框关闭后仅在确实持有 token（登录成功）时重载；用户取消不该触发 401 → 再弹框的循环
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null && getToken()) load()
  },
)

// 图标按钮的 svg 内容（与 TestsPane 的内联 svg 风格一致，不引第三方图标库）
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

const checkIcon = () =>
  h('svg', { ...iconProps, stroke: themeVars.value.successColor }, [
    h('path', { d: 'M5 13l4 4L19 7' }),
  ])

const crossIcon = () =>
  h('svg', { ...iconProps, stroke: themeVars.value.errorColor }, [
    h('path', { d: 'M6 6l12 12M18 6L6 18' }),
  ])

// 可用性列：绿色对号或红色叉号，点击跳到对应 tab（标准模式的 Checker 跳概览）
function flagRender(key: 'generator' | 'validator' | 'solver' | 'checker', tab: string) {
  return (row: ProblemBrief) => {
    const target = key === 'checker' && row.mode === 'standard' ? 'overview' : tab
    const route = router.resolve({
      name: 'problem-detail',
      params: { displayId: row.display_id, tab: target },
    })
    return h(
      NA,
      {
        href: route.href,
        // 左键走路由跳转，不整页刷新；保留 href 以便中键 / 新标签打开
        onClick: (e: MouseEvent) => {
          e.preventDefault()
          router.push(route)
        },
        style: 'text-decoration: none',
      },
      () => (row[key] ? checkIcon() : crossIcon()),
    )
  }
}

const columns = computed<DataTableColumns<ProblemBrief>>(() => [
  { title: t('problems.displayId'), key: 'display_id', width: 120 },
  {
    title: t('problems.columnTitle'),
    key: 'title',
    render: (row) => {
      const route = router.resolve({
        name: 'problem-detail',
        params: { displayId: row.display_id, tab: 'overview' },
      })
      return h(
        NA,
        {
          href: route.href,
          // 左键走路由跳转，不整页刷新；保留 href 以便中键 / 新标签打开
          onClick: (e: MouseEvent) => {
            e.preventDefault()
            router.push(route)
          },
          style: 'text-decoration: none',
        },
        () => row.title,
      )
    },
  },
  {
    title: t('problems.testdataCount'),
    key: 'testdata_count',
    width: 110,
    render: (row) => {
      const route = router.resolve({
        name: 'problem-detail',
        params: { displayId: row.display_id, tab: 'tests' },
      })
      const text = `${row.testdata_passed} / ${row.testdata_count}`
      const allPassed = row.testdata_count > 0 && row.testdata_passed === row.testdata_count
      return h(NTooltip, null, {
        trigger: () =>
          h(
            NA,
            {
              href: route.href,
              // 左键走路由跳转，不整页刷新；保留 href 以便中键 / 新标签打开
              onClick: (e: MouseEvent) => {
                e.preventDefault()
                router.push(route)
              },
              style: `text-decoration: none; color: ${
                allPassed ? themeVars.value.successColor : themeVars.value.errorColor
              }`,
            },
            () => [allPassed ? checkIcon() : crossIcon(), ' ', text],
          ),
        default: () => t('problems.testdataTip'),
      })
    },
  },
  {
    title: t('problems.generator'),
    key: 'generator',
    width: 100,
    render: flagRender('generator', 'generator'),
  },
  {
    title: t('problems.validator'),
    key: 'validator',
    width: 100,
    render: flagRender('validator', 'validator'),
  },
  {
    title: t('problems.solver'),
    key: 'solver',
    width: 100,
    render: flagRender('solver', 'solver'),
  },
  {
    title: t('problems.checker'),
    key: 'checker',
    width: 100,
    render: flagRender('checker', 'checker'),
  },
  {
    title: t('problems.actions'),
    key: 'actions',
    width: 90,
    render: (row) =>
      h(
        NPopconfirm,
        { onPositiveClick: () => remove(row.display_id) },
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
          default: () => t('problems.deleteConfirm'),
        },
      ),
  },
])

// ---- 新增题目 ----

const showCreate = ref(false)
const creating = ref(false)
const formRef = ref<FormInst | null>(null)
const form = reactive({ display_id: '', title: '' })

const rules = computed<FormRules>(() => ({
  display_id: [
    { required: true, message: t('problem.validateDisplayId') },
    {
      pattern: /^[A-Za-z0-9][A-Za-z0-9_-]*$/,
      message: t('problems.displayIdPattern'),
    },
  ],
  title: [{ required: true, message: t('problem.validateTitle') }],
}))

function openCreate() {
  form.display_id = ''
  form.title = ''
  showCreate.value = true
}

async function submitCreate() {
  try {
    await formRef.value?.validate()
  } catch {
    return
  }
  creating.value = true
  try {
    const problem = await createProblem({ display_id: form.display_id, title: form.title })
    showCreate.value = false
    message.success(t('problems.created'))
    router.push({
      name: 'problem-detail',
      params: { displayId: problem.display_id, tab: 'overview' },
    })
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
  } finally {
    creating.value = false
  }
}

async function remove(displayId: string) {
  try {
    await deleteProblem(displayId)
    message.success(t('problems.deleted'))
    load()
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
  }
}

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
    // 回到第一页；page 变化会经 watch(page) 触发加载，已是第一页时手动加载
    if (page.value !== 1) {
      page.value = 1
    } else {
      load()
    }
  },
}))
</script>

<template>
  <n-space vertical :size="12">
    <n-space justify="end">
      <n-button type="primary" @click="openCreate">{{ t('problems.add') }}</n-button>
    </n-space>
    <n-data-table
      :columns="columns"
      :data="items"
      :loading="loading"
      :pagination="pagination"
      :scroll-x="1100"
      remote
    />
  </n-space>
  <n-modal v-model:show="showCreate" preset="card" :title="t('problems.add')" style="width: 480px">
    <n-form ref="formRef" :model="form" :rules="rules" label-placement="top">
      <n-form-item :label="t('problems.displayId')" path="display_id">
        <n-input v-model:value="form.display_id" :placeholder="t('problems.displayIdPattern')" />
      </n-form-item>
      <n-form-item :label="t('problems.titleLabel')" path="title">
        <n-input v-model:value="form.title" />
      </n-form-item>
      <n-space justify="end">
        <n-button @click="showCreate = false">{{ t('tests.cancel') }}</n-button>
        <n-button type="primary" :loading="creating" @click="submitCreate">
          {{ t('tests.create') }}
        </n-button>
      </n-space>
    </n-form>
  </n-modal>
</template>
