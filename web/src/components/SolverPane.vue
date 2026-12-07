<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, useMessage } from 'naive-ui'
import { listCodeAssets, type CodeAssetItem } from '@/api/problems'
import { ApiError } from '@/api/request'
import { apiErrorMessage } from '@/utils/errorMessage'
import { useAuthModalStore } from '@/stores/authModal'
import SolverItemPane from '@/components/SolverItemPane.vue'

// Solver 面板：顺序渲染全部 solver，条目之间用分割线隔开；「新增」追加一个空编辑块
const props = defineProps<{ displayId: string }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const items = ref<CodeAssetItem[]>([])
const showNew = ref(false)
const loading = ref(false)

// tests 之外的分页接口统一 page_size ≤ 100，循环取满
async function load() {
  if (!props.displayId) return
  loading.value = true
  try {
    const all: CodeAssetItem[] = []
    let page = 1
    for (;;) {
      const data = await listCodeAssets(props.displayId, 'solver', page, 100)
      all.push(...data.items)
      if (all.length >= data.total || data.items.length === 0) break
      page++
    }
    items.value = all
    // 一条都没有时直接给一个新建编辑块
    showNew.value = all.length === 0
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

watch(() => props.displayId, load, { immediate: true })

watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

function add() {
  showNew.value = true
}

// 某条被设为标程后，把其它条目的开关本地同步置 false（库里互斥由后端保证）
function clearOtherStandard(current: CodeAssetItem) {
  items.value = items.value.map((it) =>
    it.id === current.id || !it.standard ? it : { ...it, standard: false },
  )
}

// 新建 / 删除成功后刷新列表；新建块随列表更新自然收起
function onChanged() {
  showNew.value = false
  void load()
}
</script>

<template>
  <div v-if="loading" class="pane-loading" />
  <template v-else>
    <template v-for="(item, index) in items" :key="item.id">
      <hr v-if="index > 0" class="item-divider" />
      <SolverItemPane
        :display-id="displayId"
        :solver="item"
        @changed="onChanged"
        @standard-set="clearOtherStandard(item)"
      />
    </template>
    <template v-if="showNew">
      <hr v-if="items.length > 0" class="item-divider" />
      <SolverItemPane :display-id="displayId" :solver="null" @changed="onChanged" />
    </template>
    <div v-if="!showNew" class="toolbar">
      <n-button type="primary" size="small" @click="add">
        {{ t('codeAssets.add') }}
      </n-button>
    </div>
  </template>
</template>

<style scoped>
.pane-loading {
  min-height: 120px;
}

.item-divider {
  border: none;
  border-top: 1px solid var(--border);
  margin: 24px 0;
}

.toolbar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
