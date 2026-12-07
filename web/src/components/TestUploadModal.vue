<script setup lang="ts">
import { computed, h, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NDataTable,
  NInput,
  NModal,
  NUpload,
  useMessage,
  type DataTableColumns,
  type UploadFileInfo,
} from 'naive-ui'
import { uploadTest } from '@/api/problems'
import { ApiError } from '@/api/request'
import { apiErrorMessage } from '@/utils/errorMessage'
import { useAuthModalStore } from '@/stores/authModal'

const props = defineProps<{
  displayId: string
  show: boolean
}>()
const emit = defineEmits<{ 'update:show': [value: boolean]; saved: [count: number] }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

type PairStatus = 'pending' | 'uploading' | 'done' | 'failed'

interface Pair {
  id: number
  name: string
  input: File | null
  output: File | null
  status: PairStatus
  error: string
}

const pairs = ref<Pair[]>([])
const unpaired = ref<string[]>([])
const submitting = ref(false)
let pairSeq = 0

// 按「文件名去扩展名」配对 .in / .ans（大小写不敏感），配不上的文件列出来提示
function rebuild(fileList: UploadFileInfo[]) {
  const inputs = new Map<string, File>()
  const outputs = new Map<string, File>()
  const stray: string[] = []
  for (const info of fileList) {
    const file = info.file
    if (!file) continue
    const dot = file.name.lastIndexOf('.')
    const stem = dot > 0 ? file.name.slice(0, dot) : file.name
    const ext = dot > 0 ? file.name.slice(dot).toLowerCase() : ''
    if (ext === '.in') inputs.set(stem, file)
    else if (ext === '.ans') outputs.set(stem, file)
    else stray.push(file.name)
  }
  const stems = new Set([...inputs.keys(), ...outputs.keys()])
  pairs.value = [...stems].map((stem) => ({
    id: pairSeq++,
    name: stem,
    input: inputs.get(stem) ?? null,
    output: outputs.get(stem) ?? null,
    status: inputs.has(stem) && outputs.has(stem) ? 'pending' : 'failed',
    error: inputs.has(stem) ? t('tests.uploadMissingAns') : t('tests.uploadMissingIn'),
  }))
  unpaired.value = stray
}

function removePair(id: number) {
  pairs.value = pairs.value.filter((pair) => pair.id !== id)
}

const canSubmit = computed(
  () => pairs.value.some((pair) => pair.status === 'pending') && !submitting.value,
)

async function submit() {
  const todo = pairs.value.filter((pair) => pair.status === 'pending')
  if (todo.length === 0) {
    message.warning(t('tests.uploadEmpty'))
    return
  }
  submitting.value = true
  let ok = 0
  let fail = 0
  try {
    for (const pair of todo) {
      pair.status = 'uploading'
      pair.error = ''
      try {
        await uploadTest(props.displayId, pair.name, pair.input!, pair.output!)
        pair.status = 'done'
        ok += 1
      } catch (err) {
        pair.status = 'failed'
        pair.error = apiErrorMessage(err, t)
        if (err instanceof ApiError && err.status === 401) {
          authModalStore.open('login')
          break
        }
        fail += 1
      }
    }
    if (ok > 0) {
      message.success(t('tests.uploadDone', { ok, fail }))
      emit('saved', ok)
      emit('update:show', false)
    } else if (fail > 0) {
      message.error(t('tests.uploadAllFailed', { fail }))
    }
  } finally {
    submitting.value = false
  }
}

const columns = computed<DataTableColumns<Pair>>(() => [
  {
    title: t('tests.name'),
    key: 'name',
    render: (row) =>
      h(NInput, {
        value: row.name,
        maxlength: 128,
        disabled: row.status === 'uploading' || row.status === 'done',
        'onUpdate:value': (value: string) => {
          row.name = value
        },
      }),
  },
  {
    title: t('tests.inFile'),
    key: 'input',
    render: (row) => row.input?.name ?? t('common.fileNotChosen'),
  },
  {
    title: t('tests.ansFile'),
    key: 'output',
    render: (row) => row.output?.name ?? t('common.fileNotChosen'),
  },
  {
    title: t('tests.uploadStatus'),
    key: 'status',
    render: (row) => {
      const map: Record<PairStatus, string> = {
        pending: t('tests.uploadPending'),
        uploading: t('tests.uploadUploading'),
        done: t('tests.uploadDoneRow'),
        failed: row.error || t('tests.uploadFailed'),
      }
      return map[row.status]
    },
  },
  {
    title: '',
    key: 'actions',
    width: 60,
    render: (row) =>
      row.status === 'done'
        ? null
        : h(
            NButton,
            { size: 'small', quaternary: true, type: 'error', onClick: () => removePair(row.id) },
            { default: () => t('tests.cancel') },
          ),
  },
])
</script>

<template>
  <n-modal
    :show="show"
    preset="card"
    style="width: 720px"
    :title="t('tests.addUpload')"
    @update:show="(value: boolean) => emit('update:show', value)"
  >
    <n-upload
      multiple
      :default-upload="false"
      accept=".in,.ans"
      :show-file-list="false"
      @update:file-list="rebuild"
    >
      <n-button>{{ t('tests.uploadPick') }}</n-button>
    </n-upload>
    <p v-if="unpaired.length > 0" class="upload-warning">
      {{ t('tests.uploadUnpaired') }}{{ unpaired.join('、') }}
    </p>
    <n-data-table :columns="columns" :data="pairs" size="small" class="upload-table" />
    <div class="upload-actions">
      <n-button :disabled="submitting" @click="emit('update:show', false)">
        {{ t('tests.cancel') }}
      </n-button>
      <n-button type="primary" :loading="submitting" :disabled="!canSubmit" @click="submit">
        {{ t('tests.uploadSubmit') }}
      </n-button>
    </div>
  </n-modal>
</template>

<style scoped>
.upload-warning {
  margin: 8px 0;
  color: #d03050;
  word-break: break-all;
}

.upload-table {
  margin-top: 12px;
}

.upload-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
</style>
