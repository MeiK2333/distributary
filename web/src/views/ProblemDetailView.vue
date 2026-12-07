<script setup lang="ts">
import { computed, h, onUnmounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NResult,
  NSelect,
  NSpin,
  NTabPane,
  NTabs,
  useMessage,
  useDialog,
  type FormInst,
  type FormRules,
} from 'naive-ui'
import {
  getProblem,
  listSamples,
  updateProblem,
  type DisplayFormat,
  type JudgeMode,
  type JudgeStyle,
  type ProblemDetail,
  type SampleItem,
} from '@/api/problems'
import { ApiError, getToken } from '@/api/request'
import { apiErrorMessage } from '@/utils/errorMessage'
import { useAuthModalStore } from '@/stores/authModal'
import StatementContent from '@/components/StatementContent.vue'
import TestsPane from '@/components/TestsPane.vue'
import SingleCodeAssetPane from '@/components/SingleCodeAssetPane.vue'
import SolverPane from '@/components/SolverPane.vue'
import AttachmentsPane from '@/components/AttachmentsPane.vue'
import ExportPane from '@/components/ExportPane.vue'
import DualContentView from '@/components/DualContentView.vue'
import { setPageTitle } from '@/utils/title'

const route = useRoute()
const router = useRouter()
const { t, locale } = useI18n()
const authModalStore = useAuthModalStore()

const problem = ref<ProblemDetail | null>(null)
const samples = ref<SampleItem[]>([])
const loading = ref(false)
const notFound = ref(false)
const activeTab = computed(() => {
  const tab = String(route.params.tab ?? 'overview')
  return subTabs.value.includes(tab as (typeof subTabs.value)[number]) ? tab : 'overview'
})

// tab 绑定路由：切 tab 即跳 /problems/:displayId/:tab（含 overview）
function switchTab(tab: string) {
  if (tab === activeTab.value) return
  void router.push({
    name: 'problem-detail',
    params: { displayId: displayId.value, tab },
  })
}
const message = useMessage()
const dialog = useDialog()

const displayId = computed(() => String(route.params.displayId ?? ''))

// 加载成功后用题目标题替换浏览器标签页标题；语言切换时同样保持同步
watch(
  () => [problem.value?.title, locale.value] as const,
  ([title]) => setPageTitle(title ?? t('problems.title')),
)

// 概览之外的 Tabs；Generator / Validator / Solver / Checker 为专有名词，不翻译
// 标准判定（standard）无 special judge，不显示 Checker；
// 依据的是已保存的 problem.mode 而非右侧表单值，仅在加载 / 保存后生效
const subTabs = computed(() => {
  const tabs = [
    'tests',
    'generator',
    'validator',
    'solver',
    'checker',
    'attachments',
    'export',
  ] as const
  return problem.value?.mode === 'standard' ? tabs.filter((tab) => tab !== 'checker') : [...tabs]
})

// URL 里的 tab 非法（如 standard 模式访问 /checker）时显示回退 overview，同时修正地址栏
watch(
  [() => route.params.tab, subTabs] as const,
  ([tab]) => {
    const raw = String(tab ?? 'overview')
    if (
      !loading.value &&
      problem.value !== null &&
      raw !== 'overview' &&
      !subTabs.value.includes(raw as (typeof subTabs.value)[number])
    ) {
      void router.replace({
        name: 'problem-detail',
        params: { displayId: displayId.value, tab: 'overview' },
      })
    }
  },
  { immediate: true },
)

// testlib 相关 tab 附带 OI Wiki 外链
const testlibDocLinks: Partial<Record<(typeof subTabs.value)[number], string>> = {
  generator: 'https://oi-wiki.org/tools/testlib/generator/',
  validator: 'https://oi-wiki.org/tools/testlib/validator/',
  checker: 'https://oi-wiki.org/tools/testlib/checker/',
}

function renderTabLabel(tab: string) {
  const href = testlibDocLinks[tab as keyof typeof testlibDocLinks]
  const label = t(`problem.tab_${tab}`)
  if (!href) return label
  return h('span', { class: 'tab-label' }, [
    label,
    h(
      'a',
      {
        href,
        target: '_blank',
        rel: 'noopener noreferrer',
        class: 'tab-doc-link',
        title: 'OI Wiki',
        onClick: (e: MouseEvent) => e.stopPropagation(),
      },
      '↗',
    ),
  ])
}

// 间距放在 pane 自身而非 wrapper：animated 离场的 pane 会被绝对定位到 wrapper 顶部，
// wrapper 若有 padding，旧内容会先上跳一段再随淡入回位
const tabsThemeOverrides = { panePaddingMedium: '28px 0 0 0' }

async function load() {
  if (!displayId.value) return
  loading.value = true
  notFound.value = false
  try {
    problem.value = await getProblem(displayId.value)
    samples.value = await listSamples(displayId.value)
  } catch (err) {
    problem.value = null
    samples.value = []
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    if (err instanceof ApiError && err.status === 404) {
      notFound.value = true
      return
    }
    message.error(apiErrorMessage(err, t))
  } finally {
    loading.value = false
  }
}

// 重新拉取概览的 Samples（Tests 面板增删或 sample 标记变化后调用）
async function reloadSamples() {
  if (!problem.value) return
  try {
    samples.value = await listSamples(problem.value.display_id)
  } catch {
    // 拉取失败不打断页面，保留旧 samples
  }
}

// 登录框关闭后仅在确实持有 token（登录成功）时重载；用户取消不该触发 401 → 再弹框的循环
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null && getToken()) load()
  },
)

watch(displayId, load, { immediate: true })

// ---- 编辑表单 ----

const form = reactive({
  display_id: '',
  title: '',
  description: '',
  input_description: '',
  output_description: '',
  hint: '',
  time_limit: 1000,
  memory_limit: 65536,
  format: 'markdown' as DisplayFormat,
  mode: 'standard' as JudgeMode,
  style: 'acm' as JudgeStyle,
})

// 数据加载后把当前值同步进表单；仅当表单无未保存修改时覆盖
function syncForm(p: ProblemDetail) {
  form.display_id = p.display_id
  form.title = p.title
  form.description = p.description
  form.input_description = p.input_description
  form.output_description = p.output_description
  form.hint = p.hint
  form.time_limit = p.time_limit
  form.memory_limit = p.memory_limit
  form.format = p.format
  form.mode = p.mode
  form.style = p.style
}

watch(problem, (p) => {
  if (p) syncForm(p)
})

// ---- 未保存修改守卫：切 tab / 切题目 / 离开页面 / 关闭浏览器时确认 ----

const dirty = computed(() => {
  const p = problem.value
  if (!p) return false
  return (
    form.display_id !== p.display_id ||
    form.title !== p.title ||
    form.description !== p.description ||
    form.input_description !== p.input_description ||
    form.output_description !== p.output_description ||
    form.hint !== p.hint ||
    form.time_limit !== p.time_limit ||
    form.memory_limit !== p.memory_limit ||
    form.format !== p.format ||
    form.mode !== p.mode ||
    form.style !== p.style
  )
})

/** dirty 时弹确认框；resolve(true) = 放弃修改继续导航。 */
function confirmLeave(): Promise<boolean> {
  if (!dirty.value) return Promise.resolve(true)
  return new Promise((resolve) => {
    dialog.warning({
      title: t('problem.unsavedConfirm'),
      positiveText: t('problem.leaveDiscard'),
      negativeText: t('tests.cancel'),
      onPositiveClick: () => resolve(true),
      onNegativeClick: () => resolve(false),
      onClose: () => resolve(false),
      onMaskClick: () => resolve(false),
    })
  })
}

// 切 tab 与换题目是同一路由内的参数更新，走 update；跳去别的页面走 leave
onBeforeRouteUpdate(async () => confirmLeave())
onBeforeRouteLeave(async () => confirmLeave())

function onBeforeUnload(e: BeforeUnloadEvent) {
  if (dirty.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}
window.addEventListener('beforeunload', onBeforeUnload)
onUnmounted(() => window.removeEventListener('beforeunload', onBeforeUnload))

const formRef = ref<FormInst | null>(null)

// display_id / title 必填，required 规则会自动在 label 上渲染红星
const rules = computed<FormRules>(() => ({
  display_id: [
    {
      required: true,
      trigger: ['blur', 'input'],
      validator: (_rule, value: string) =>
        value.trim().length > 0 ? true : new Error(t('problem.validateDisplayId')),
    },
  ],
  title: [
    {
      required: true,
      trigger: ['blur', 'input'],
      validator: (_rule, value: string) =>
        value.trim().length > 0 ? true : new Error(t('problem.validateTitle')),
    },
  ],
}))

const formatOptions = computed(() =>
  (['html', 'markdown', 'plain', 'latex'] as const).map((value) => ({
    value,
    label: t(`problem.format_${value}`),
  })),
)
const modeOptions = computed(() =>
  (['standard', 'special'] as const).map((value) => ({ value, label: t(`problem.mode_${value}`) })),
)
const styleOptions = computed(() =>
  (['acm', 'oi'] as const).map((value) => ({ value, label: t(`problem.style_${value}`) })),
)

const saving = ref(false)
const saved = ref(false)
let savedTimer: number | undefined

async function save() {
  if (!problem.value || saving.value) return
  try {
    await formRef.value?.validate()
  } catch {
    return
  }
  saving.value = true
  saved.value = false
  window.clearTimeout(savedTimer)
  const prevDisplayId = problem.value.display_id
  try {
    const updated = await updateProblem(prevDisplayId, { ...form })
    problem.value = updated
    syncForm(updated)
    saved.value = true
    savedTimer = window.setTimeout(() => {
      saved.value = false
    }, 2000)
    // display_id 变了则同步路由，保证刷新 / 分享链接仍有效（保留当前 tab）
    if (updated.display_id !== prevDisplayId) {
      router.replace({
        name: 'problem-detail',
        params: { displayId: updated.display_id, tab: activeTab.value },
      })
    }
  } catch (err) {
    message.error(apiErrorMessage(err, t))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <n-spin v-if="loading" size="large" style="display: block; margin: 48px 0" />
  <template v-else>
    <n-result
      v-if="notFound"
      status="404"
      :title="t('problem.notFoundTitle')"
      :description="t('problem.notFoundDesc', { id: displayId })"
    >
      <template #footer>
        <n-button @click="router.push({ name: 'problems' })">{{
          t('problem.backToList')
        }}</n-button>
      </template>
    </n-result>

    <n-tabs
      v-else-if="problem"
      :value="activeTab"
      type="line"
      animated
      class="detail-tabs"
      :theme-overrides="tabsThemeOverrides"
      @update:value="switchTab"
    >
      <n-tab-pane name="overview" :tab="t('problem.tab_overview')">
        <div class="detail-layout">
          <!-- 左栏：题面展示（随右侧编辑实时更新） -->
          <section class="statement">
            <h1 class="statement-title">{{ form.title || t('problem.emptyContent') }}</h1>
            <p class="statement-limits">
              <span>{{ t('problem.timeLimitValue', { ms: form.time_limit }) }}</span>
              <span>{{ t('problem.memoryLimitValue', { kib: form.memory_limit }) }}</span>
            </p>

            <h2>{{ t('problem.description') }}</h2>
            <StatementContent
              v-if="form.description"
              :content="form.description"
              :format="form.format"
            />
            <p v-else class="statement-text">{{ t('problem.emptyContent') }}</p>

            <h2>{{ t('problem.inputFormat') }}</h2>
            <StatementContent
              v-if="form.input_description"
              :content="form.input_description"
              :format="form.format"
            />
            <p v-else class="statement-text">{{ t('problem.emptyContent') }}</p>

            <h2>{{ t('problem.outputFormat') }}</h2>
            <StatementContent
              v-if="form.output_description"
              :content="form.output_description"
              :format="form.format"
            />
            <p v-else class="statement-text">{{ t('problem.emptyContent') }}</p>

            <template v-if="samples.length > 0">
              <h2>{{ t('problem.samples') }}</h2>
              <section v-for="(sample, index) in samples" :key="sample.id" class="sample">
                <h3 class="sample-title">{{ t('problem.sampleOf', { index: index + 1 }) }}</h3>
                <DualContentView :input="sample.input" :output="sample.output" :editable="false" />
              </section>
            </template>

            <template v-if="form.hint">
              <h2>{{ t('problem.hint') }}</h2>
              <StatementContent :content="form.hint" :format="form.format" />
            </template>
          </section>

          <!-- 分割线 -->
          <div class="divider" aria-hidden="true" />

          <!-- 右栏：编辑表单 -->
          <section class="editor">
            <n-form ref="formRef" :model="form" :rules="rules" label-placement="top" size="small">
              <div class="form-grid">
                <n-form-item path="display_id" :label="t('problems.displayId')">
                  <n-input v-model:value="form.display_id" />
                </n-form-item>
                <n-form-item path="title" :label="t('problems.columnTitle')">
                  <n-input v-model:value="form.title" />
                </n-form-item>
              </div>

              <div class="form-grid form-grid-3">
                <n-form-item :label="t('problem.timeLimit')">
                  <n-input-number
                    v-model:value="form.time_limit"
                    :min="1"
                    :step="100"
                    style="width: 100%"
                  >
                    <template #suffix>ms</template>
                  </n-input-number>
                </n-form-item>
                <n-form-item :label="t('problem.memoryLimit')">
                  <n-input-number
                    v-model:value="form.memory_limit"
                    :min="1"
                    :step="1024"
                    style="width: 100%"
                  >
                    <template #suffix>KiB</template>
                  </n-input-number>
                </n-form-item>
                <n-form-item :label="t('problem.format')">
                  <n-select v-model:value="form.format" :options="formatOptions" />
                </n-form-item>
                <n-form-item :label="t('problem.judgeMode')">
                  <n-select v-model:value="form.mode" :options="modeOptions" />
                </n-form-item>
                <n-form-item :label="t('problem.judgeStyle')">
                  <n-select v-model:value="form.style" :options="styleOptions" />
                </n-form-item>
              </div>

              <n-form-item :label="t('problem.description')">
                <n-input v-model:value="form.description" type="textarea" :rows="4" />
              </n-form-item>
              <n-form-item :label="t('problem.inputFormat')">
                <n-input v-model:value="form.input_description" type="textarea" :rows="3" />
              </n-form-item>
              <n-form-item :label="t('problem.outputFormat')">
                <n-input v-model:value="form.output_description" type="textarea" :rows="3" />
              </n-form-item>
              <n-form-item :label="t('problem.hint')">
                <n-input v-model:value="form.hint" type="textarea" :rows="2" />
              </n-form-item>

              <div class="editor-actions" :class="{ 'editor-actions--dirty': dirty && !saved }">
                <n-button type="primary" :loading="saving" @click="save">{{
                  t('problem.save')
                }}</n-button>
                <span v-if="dirty && !saved" class="dirty-hint">{{
                  t('problem.unsavedHint')
                }}</span>
                <span v-if="saved" class="saved-hint">{{ t('problem.saved') }}</span>
              </div>
            </n-form>
          </section>
        </div>
      </n-tab-pane>
      <!-- 不设 display-directive：默认每次激活都重建 pane，子组件重新拉取数据 -->
      <n-tab-pane v-for="tab in subTabs" :key="tab" :name="tab" :tab="renderTabLabel(tab)">
        <TestsPane
          v-if="tab === 'tests'"
          :display-id="problem?.display_id ?? ''"
          :judge-style="problem?.style ?? 'acm'"
          :mode="problem?.mode ?? 'standard'"
          @changed="reloadSamples"
          @goto="switchTab($event)"
        />
        <SingleCodeAssetPane
          v-else-if="tab !== 'attachments' && tab !== 'solver' && tab !== 'export'"
          :display-id="problem?.display_id ?? ''"
          :kind="tab"
        />
        <SolverPane v-else-if="tab === 'solver'" :display-id="problem?.display_id ?? ''" />
        <AttachmentsPane
          v-else-if="tab === 'attachments'"
          :display-id="problem?.display_id ?? ''"
        />
        <ExportPane v-else-if="tab === 'export'" :display-id="problem?.display_id ?? ''" />
      </n-tab-pane>
    </n-tabs>
  </template>
</template>

<style scoped>
/* tab 标签里的 OI Wiki 外链 */
.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.tab-doc-link {
  color: var(--fg-muted);
  text-decoration: none;
  font-size: 12px;
}

.tab-doc-link:hover {
  color: var(--accent);
}

.detail-layout {
  display: flex;
  align-items: flex-start;
  gap: 24px;
}

.statement {
  flex: 3;
  min-width: 0;
}

.editor {
  flex: 2;
  min-width: 0;
}

.divider {
  align-self: stretch;
  width: 1px;
  background: var(--border);
  flex: none;
}

.statement-title {
  text-align: center;
  font-size: 24px;
  margin: 0 0 8px;
}

.statement-limits {
  display: flex;
  justify-content: center;
  gap: 16px;
  margin: 0 0 20px;
  font-size: 13px;
  color: var(--fg-muted);
}

.statement h2 {
  font-size: 16px;
  margin: 20px 0 8px;
}

.statement-text {
  white-space: pre-wrap;
  line-height: 1.7;
  margin: 0;
}

.sample {
  margin: 12px 0 20px;
}

.sample-title {
  font-size: 14px;
  font-weight: 600;
  margin: 0 0 8px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 0 16px;
}

.form-grid-3 {
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
}

.editor-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  /* 吸底：表单较长时保存按钮始终可见，不用滚到底部才能保存 */
  position: sticky;
  bottom: 0;
  padding: 12px 0;
  background: var(--bg-elevated);
  border-top: 1px solid var(--border);
}

/* 有未保存修改时边界与提示用强调色，编辑状态一眼可辨 */
.editor-actions--dirty {
  border-top-color: var(--accent);
}

.dirty-hint {
  color: var(--accent);
  font-size: 13px;
}

.saved-hint {
  color: var(--accent);
  font-size: 13px;
}

/* 窄屏退化为单列，分割线转为水平 */
@media (max-width: 900px) {
  .detail-layout {
    flex-direction: column;
  }

  .divider {
    width: auto;
    height: 1px;
    align-self: stretch;
  }
}
</style>
