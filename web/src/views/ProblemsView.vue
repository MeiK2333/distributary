<script setup lang="ts">
import { computed, h, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NA, NDataTable, useMessage, type DataTableColumns, type PaginationProps } from 'naive-ui'
import { useRouter } from 'vue-router'
import { listProblems, type ProblemBrief } from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()
const router = useRouter()

const items = ref<ProblemBrief[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const data = await listProblems(page.value, pageSize.value)
    items.value = data.items
    total.value = data.total
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      // 未登录：唤起登录框，登录成功后自动重载
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    loading.value = false
  }
}

watch(page, load, { immediate: true })

// 登录框关闭（含登录成功）后若已持有 token，则重新加载列表
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

const columns = computed<DataTableColumns<ProblemBrief>>(() => [
  { title: t('problems.displayId'), key: 'display_id', width: 120 },
  {
    title: t('problems.columnTitle'),
    key: 'title',
    render: (row) => {
      const route = router.resolve({
        name: 'problem-detail',
        params: { displayId: row.display_id },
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
])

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
  <n-data-table
    :columns="columns"
    :data="items"
    :loading="loading"
    :pagination="pagination"
    remote
  />
</template>
