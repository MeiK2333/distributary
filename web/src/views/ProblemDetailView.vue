<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  NAlert,
  NButton,
  NCard,
  NDescriptions,
  NDescriptionsItem,
  NPageHeader,
  NResult,
  NTag,
  NSpin,
} from 'naive-ui'
import { getProblem, type ProblemDetail } from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()
const authModalStore = useAuthModalStore()

const problem = ref<ProblemDetail | null>(null)
const loading = ref(false)
const error = ref('')
const notFound = ref(false)

const displayId = computed(() => String(route.params.displayId ?? ''))

async function load() {
  if (!displayId.value) return
  loading.value = true
  error.value = ''
  notFound.value = false
  try {
    problem.value = await getProblem(displayId.value)
  } catch (err) {
    problem.value = null
    if (err instanceof ApiError && err.status === 401) {
      error.value = t('problems.loginRequired')
      authModalStore.open('login')
      return
    }
    if (err instanceof ApiError && err.status === 404) {
      notFound.value = true
      return
    }
    error.value = err instanceof ApiError ? err.message : t('problems.errFallback')
  } finally {
    loading.value = false
  }
}

// 登录框关闭（含登录成功）后若已持有 token，则重新加载
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

watch(displayId, load, { immediate: true })

const timeLimitLabel = computed(() =>
  problem.value ? t('problem.timeLimitValue', { ms: problem.value.time_limit }) : '',
)
const memoryLimitLabel = computed(() =>
  problem.value ? t('problem.memoryLimitValue', { mib: (problem.value.memory_limit / 1024).toFixed(0) }) : '',
)
</script>

<template>
  <n-spin v-if="loading" size="large" style="display: block; margin: 48px 0" />
  <template v-else>
    <n-alert v-if="error" type="error" :show-icon="false" style="margin-bottom: 16px">{{ error }}</n-alert>
    <n-result
      v-else-if="notFound"
      status="404"
      :title="t('problem.notFoundTitle')"
      :description="t('problem.notFoundDesc', { id: displayId })"
    >
      <template #footer>
        <n-button @click="router.push({ name: 'problems' })">{{ t('problem.backToList') }}</n-button>
      </template>
    </n-result>

    <template v-else-if="problem">
      <n-page-header :title="problem.title" :subtitle="problem.display_id" style="margin-bottom: 16px" />

      <n-descriptions :column="2" size="small" label-placement="left" bordered style="margin-bottom: 16px">
        <n-descriptions-item :label="t('problem.timeLimit')">{{ timeLimitLabel }}</n-descriptions-item>
        <n-descriptions-item :label="t('problem.memoryLimit')">{{ memoryLimitLabel }}</n-descriptions-item>
        <n-descriptions-item :label="t('problem.judgeMode')">
          <n-tag size="small">{{ t(`problem.mode_${problem.mode}`) }}</n-tag>
        </n-descriptions-item>
        <n-descriptions-item :label="t('problem.judgeStyle')">
          <n-tag size="small">{{ t(`problem.style_${problem.style}`) }}</n-tag>
        </n-descriptions-item>
      </n-descriptions>

      <n-card :title="t('problem.description')" style="margin-bottom: 16px">
        <!-- html 格式为出题者自己填写的内容，直接渲染；markdown/latex/plain 第一版按纯文本展示 -->
        <div v-if="problem.format === 'html'" class="problem-html" v-html="problem.description" />
        <div v-else class="problem-text">{{ problem.description || t('problem.emptyContent') }}</div>
      </n-card>

      <n-card :title="t('problem.inputFormat')" style="margin-bottom: 16px">
        <div class="problem-text">{{ problem.input_description || t('problem.emptyContent') }}</div>
      </n-card>

      <n-card :title="t('problem.outputFormat')" style="margin-bottom: 16px">
        <div class="problem-text">{{ problem.output_description || t('problem.emptyContent') }}</div>
      </n-card>

      <n-card v-if="problem.hint" :title="t('problem.hint')">
        <div class="problem-text">{{ problem.hint }}</div>
      </n-card>
    </template>
  </template>
</template>

<style scoped>
.problem-text {
  white-space: pre-wrap;
  line-height: 1.7;
}

.problem-html :deep(img) {
  max-width: 100%;
}
</style>
