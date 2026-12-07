<script setup lang="ts">
import { computed, h, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Eta } from 'eta'
import {
  NButton,
  NDataTable,
  NForm,
  NFormItem,
  NInput,
  NInputNumber,
  NModal,
  NTooltip,
  useMessage,
  useThemeVars,
  type DataTableColumns,
} from 'naive-ui'
import {
  getGeneratorRun,
  startGeneratorRun,
  type CodeAssetItem,
  type GeneratorRun,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { apiErrorMessage } from '@/utils/errorMessage'
import { streamSse } from '@/api/sse'
import { useAuthModalStore } from '@/stores/authModal'

const props = defineProps<{
  displayId: string
  generator: CodeAssetItem
  show: boolean
}>()
const emit = defineEmits<{ 'update:show': [value: boolean]; saved: [] }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

// 名称前缀 + 命令行模板（Eta，变量 no = 组号）+ 数量，渲染成逐行表格、每行可改
const defaultTemplate = '--case=<%= no %>'
const defaultCount = 3
const namePrefix = ref('data')
const argsTemplate = ref(defaultTemplate)
// NInputNumber 清空时给 null
const count = ref<number | null>(defaultCount)
// 命令行不做 HTML 转义
const eta = new Eta({ autoEscape: false, useWith: true })

interface RunGroup {
  index: number
  name: string
  args: string
}

function openModal() {
  namePrefix.value = 'data'
  argsTemplate.value = defaultTemplate
  count.value = defaultCount
  resetGroups()
  caseStates.value = {}
  showFormError.value = ''
  runError.value = ''
}

// 每组的名字 / 命令行由上面的表单渲染（可用变量 no = 组号），渲染结果可在表格里逐行改
const runGroups = ref<RunGroup[]>([])
const templateError = ref('')
const showFormError = ref('')
// 运行失败时留在弹窗里展示的错误（成功则自动关闭）
const runError = ref('')

function resetGroups() {
  let error = ''
  const total = count.value ?? 0
  runGroups.value = Array.from({ length: total }, (_, i) => {
    let args = ''
    try {
      // Eta v4 的 render() 是文件模板（需要 views 目录），内联字符串必须用 renderString()
      args = String(eta.renderString(argsTemplate.value, { no: i + 1 }))
    } catch (err) {
      // 模板语法错误或引用了未定义的变量：命令行留空，错误显示在表单下方
      error = err instanceof Error ? err.message : String(err)
    }
    return { index: i + 1, name: `${namePrefix.value}${i + 1}`, args }
  })
  templateError.value = error
}

watch(() => [namePrefix.value, argsTemplate.value, count.value], resetGroups)

const groupColumns = computed<DataTableColumns<RunGroup>>(() => {
  const cols: DataTableColumns<RunGroup> = [
    { title: t('tests.genGroupIndex'), key: 'index', width: 60 },
  ]
  // 执行中追加时间线列：生成 → 校验 → 求解 → 判定，随进度事件逐节点点亮
  if (running.value) {
    cols.push({ title: t('tests.genTimeline'), key: 'timeline', width: 170, render: timelineCell })
  }
  cols.push(
    {
      title: t('tests.genTestName'),
      key: 'name',
      width: 170,
      render: (row) =>
        h(NInput, {
          value: row.name,
          size: 'small',
          maxlength: 128,
          disabled: running.value,
          onUpdateValue: (value: string) => {
            row.name = value
          },
        }),
    },
    {
      title: t('tests.genCommandLine'),
      key: 'args',
      render: (row) =>
        h(NInput, {
          value: row.args,
          size: 'small',
          maxlength: 4096,
          disabled: running.value,
          onUpdateValue: (value: string) => {
            row.args = value
          },
        }),
    },
  )
  return cols
})

// ---- 时间线：与 TestsPane 同风格，节点灰 = 未执行，绿 = 通过，红 = 未通过；正在执行的组闪烁 ----

// 该组的流水线是否已到终态：任一节点 false 即短路结束，checked 非 null 即全程完成
function pipelineDone(state: CaseState | undefined): boolean {
  if (!state) return false
  if (state.validated === false) return true
  if (state.solved === false) return true
  return state.checked !== null && state.checked !== undefined
}

// 正在执行的组 = 已开始（verdict 出现）但流水线未终态的组，至多一个
const activeIndex = computed<number | null>(() => {
  for (const [indexStr, state] of Object.entries(caseStates.value)) {
    if (state.verdict !== undefined && !pipelineDone(state)) return Number(indexStr)
  }
  return null
})

const timelineCell = (row: RunGroup) => {
  const state = caseStates.value[row.index]
  const nodes: { label: string; value: boolean | null }[] = [
    {
      label: t('tests.genStageGenerate'),
      value: state?.verdict == null ? null : state.verdict === 'ACCEPTED',
    },
    { label: t('problem.tab_validator'), value: state?.validated ?? null },
    { label: t('problem.tab_solver'), value: state?.solved ?? null },
    { label: t('problem.tab_checker'), value: state?.checked ?? null },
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
  const isRunning = (nodeIndex: number) =>
    activeIndex.value === row.index &&
    nodes.slice(0, nodeIndex).every((node) => node.value === true) &&
    nodes[nodeIndex]?.value === null
  return h(
    'div',
    { style: { display: 'flex', alignItems: 'center', width: '100%' } },
    nodes.map((node, index) => {
      const dot = h(
        NTooltip,
        {},
        {
          trigger: () =>
            h('span', {
              class: isRunning(index) ? 'gen-run-stage-dot-running' : undefined,
              style: {
                width: '9px',
                height: '9px',
                borderRadius: '50%',
                display: 'block',
                flexShrink: '0',
                backgroundColor: isRunning(index)
                  ? themeVars.value.warningColor
                  : colorOf(node.value),
              },
            }),
          default: () =>
            `${node.label}：${isRunning(index) ? t('tests.stageRunning') : statusOf(node.value)}`,
        },
      )
      const line =
        index > 0
          ? h('span', {
              style: {
                flex: '1',
                height: '2px',
                minWidth: '10px',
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

// ---- 进度：提交后订阅 SSE（progress 按 index 合并，done 判终态），失败回退轮询 ----

const submitting = ref(false)
const running = ref(false)
// 每组的时间线状态：生成（verdict）+ 流水线三节点（validated / solved / checked）
interface CaseState {
  verdict?: string | null
  validated?: boolean | null
  solved?: boolean | null
  checked?: boolean | null
}
const caseStates = ref<Record<number, CaseState>>({})
const themeVars = useThemeVars()
const RUN_TIMEOUT_MS = 30 * 60 * 1000
const POLL_MS_FALLBACK = 2000
let abort: AbortController | null = null
let timer: ReturnType<typeof setTimeout> | null = null
let poll: ReturnType<typeof setInterval> | null = null

function stopTimers() {
  if (timer !== null) {
    clearTimeout(timer)
    timer = null
  }
  if (poll !== null) {
    clearInterval(poll)
    poll = null
  }
}

function finish(ok: boolean, error: string) {
  if (!running.value) return
  running.value = false
  stopTimers()
  abort?.abort()
  abort = null
  emit('saved')
  if (ok) {
    runError.value = ''
    emit('update:show', false)
    message.success(t('tests.genDone'))
  } else {
    // 失败不自动关弹窗：保留时间线与错误详情供用户查看
    runError.value = error || t('tests.genFailed')
    message.error(runError.value)
  }
}

function report(result: GeneratorRun) {
  if (result.status === 'ok') finish(true, '')
  else if (result.status === 'failed') finish(false, result.error || t('tests.genFailed'))
  else finish(false, result.error || t('problems.errFallback'))
}

function startPolling(generatorId: number, runId: string) {
  poll = setInterval(() => {
    void (async () => {
      try {
        const result = await getGeneratorRun(props.displayId, generatorId, runId)
        if (result.status !== 'incomplete') report(result)
      } catch {
        // 轮询期间的偶发失败不提示，等下一轮
      }
    })()
  }, POLL_MS_FALLBACK)
}

function startSubscription(generatorId: number, runId: string) {
  const controller = new AbortController()
  abort = controller
  let finished = false

  const stopForFallback = () => {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
    if (abort === controller) abort = null
    startPolling(generatorId, runId)
  }

  const conclude = (payload: Record<string, unknown>) => {
    finished = true
    stopTimers()
    controller.abort()
    if (abort === controller) abort = null
    const status = String(payload.status ?? '')
    if (status === 'ok') finish(true, '')
    else finish(false, String(payload.error ?? '') || t('tests.genFailed'))
  }

  const handleEvent = (_event: string, data: unknown) => {
    if (typeof data !== 'object' || data === null) return
    const payload = data as Record<string, unknown>
    const index = typeof payload.index === 'number' ? payload.index : null
    if (index !== null) {
      const state = caseStates.value[index] ?? {}
      if (
        payload.stage === 'pipeline' &&
        typeof payload.fields === 'object' &&
        payload.fields !== null
      ) {
        Object.assign(state, payload.fields)
      } else if (typeof payload.verdict !== 'undefined') {
        state.verdict = payload.verdict as string | null
      }
      caseStates.value = { ...caseStates.value, [index]: state }
    }
    if (payload.status !== undefined && payload.status !== 'incomplete') {
      conclude(payload)
    }
  }

  timer = setTimeout(() => {
    finish(false, t('tests.genTimeout'))
  }, RUN_TIMEOUT_MS)

  void (async () => {
    try {
      await streamSse(
        `/api/problems/${props.displayId}/generator/${generatorId}/runs/${runId}/events`,
        handleEvent,
        { signal: controller.signal },
      )
      // 流正常关闭但没收到 done：回退到轮询兜底
      if (!finished) stopForFallback()
    } catch {
      if (controller.signal.aborted || finished) return
      stopForFallback()
    }
  })()
}

async function submit() {
  if (runGroups.value.length === 0) {
    showFormError.value = t('tests.genCasesRequired')
    return
  }
  if (runGroups.value.some((group) => !group.name.trim())) {
    showFormError.value = t('tests.genNameRequired')
    return
  }
  showFormError.value = ''
  submitting.value = true
  const cases = runGroups.value.map((group) => ({ name: group.name, args: group.args }))
  try {
    const result = await startGeneratorRun(props.displayId, props.generator.id, cases)
    submitting.value = false
    running.value = true
    caseStates.value = {}
    startSubscription(props.generator.id, result.run_id)
  } catch (err) {
    submitting.value = false
    if (err instanceof ApiError && err.status === 401) {
      message.error(t('problems.loginRequired'))
      authModalStore.open('login')
      return
    }
    message.error(apiErrorMessage(err, t))
  }
}

onUnmounted(() => {
  stopTimers()
  abort?.abort()
})

watch(
  () => props.show,
  (show) => {
    // 运行中重开弹窗：保留进行中的任务状态，不重置表单
    if (show && !running.value) openModal()
  },
)
</script>

<template>
  <n-modal
    :show="show"
    preset="card"
    style="width: 720px"
    :title="t('tests.genRunTitle')"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-form label-placement="top">
      <div class="gen-form-row">
        <n-form-item :label="t('tests.genNamePrefix')">
          <n-input v-model:value="namePrefix" :maxlength="100" placeholder="data" />
        </n-form-item>
        <n-form-item :label="t('tests.genCount')">
          <n-input-number v-model:value="count" :min="1" :max="100" />
        </n-form-item>
      </div>
      <n-form-item :label="t('tests.genTemplate')">
        <n-input v-model:value="argsTemplate" :maxlength="4096" placeholder="--case=<%= no %>" />
      </n-form-item>
    </n-form>
    <div v-if="templateError" class="gen-error">{{ templateError }}</div>
    <div v-else-if="showFormError" class="gen-error">{{ showFormError }}</div>
    <n-data-table
      size="small"
      :columns="groupColumns"
      :data="runGroups"
      :row-key="(row: RunGroup) => row.index"
      :max-height="260"
    />
    <div class="gen-actions">
      <!-- 运行中也可关闭：任务在后台继续，进度由 SSE / 轮询照常推进 -->
      <n-button @click="emit('update:show', false)">{{ t('tests.cancel') }}</n-button>
      <n-button type="primary" :loading="submitting || running" @click="submit">
        {{ running ? t('tests.genRunning') : t('tests.genRunSubmit') }}
      </n-button>
    </div>
    <div v-if="runError" class="gen-error">{{ runError }}</div>
  </n-modal>
</template>

<style scoped>
.gen-form-row {
  display: flex;
  gap: 16px;
}

.gen-form-row :first-child {
  flex: 1;
}

.gen-error {
  margin-bottom: 8px;
  color: #d03050;
}

.gen-progress {
  margin-bottom: 12px;
  color: var(--text-secondary, #888);
}

.gen-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>

<!-- 非 scoped：时间线节点由 naive-ui 表格渲染，拿不到本组件的 scoped 属性 -->
<style>
@keyframes gen-run-stage-jump {
  0%,
  100% {
    transform: translateY(0);
  }
  50% {
    transform: translateY(-4px);
  }
}

.gen-run-stage-dot-running {
  animation: gen-run-stage-jump 0.8s ease-in-out infinite;
}
</style>
