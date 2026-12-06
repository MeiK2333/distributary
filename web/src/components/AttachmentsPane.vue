<script setup lang="ts">
import { computed, h, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NDataTable,
  NModal,
  NPopconfirm,
  NUpload,
  useMessage,
  type DataTableColumns,
  type UploadFileInfo,
} from 'naive-ui'
import {
  deleteAttachment,
  downloadAttachment,
  listAttachments,
  uploadAttachment,
  type AttachmentItem,
} from '@/api/attachments'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

const props = defineProps<{ displayId: string }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const items = ref<AttachmentItem[]>([])
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    items.value = await listAttachments(props.displayId)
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

// ---- 上传模态框：选文件入队列 → 点上传逐个提交 ----

const showUpload = ref(false)
const uploading = ref(false)

interface Pending {
  id: number
  file: File
  status: 'pending' | 'uploading' | 'done' | 'failed'
  error: string
}
const pending = ref<Pending[]>([])
let pendingSeq = 0

function onPick(fileList: UploadFileInfo[]) {
  pending.value = fileList
    .map((info) => info.file)
    .filter((file): file is File => file !== null)
    .map((file) => ({
      id: pendingSeq++,
      file,
      status: 'pending' as const,
      error: '',
    }))
}

function removePending(id: number) {
  pending.value = pending.value.filter((row) => row.id !== id)
}

const canUpload = computed(
  () => pending.value.some((row) => row.status === 'pending') && !uploading.value,
)

async function submitUpload() {
  const todo = pending.value.filter((row) => row.status === 'pending')
  if (todo.length === 0) {
    message.warning(t('attachment.uploadEmpty'))
    return
  }
  uploading.value = true
  let ok = 0
  let fail = 0
  try {
    for (const row of todo) {
      row.status = 'uploading'
      row.error = ''
      try {
        await uploadAttachment(props.displayId, row.file)
        row.status = 'done'
        ok += 1
      } catch (err) {
        row.status = 'failed'
        row.error = err instanceof ApiError ? err.message : t('problems.errFallback')
        if (err instanceof ApiError && err.status === 401) {
          authModalStore.open('login')
          break
        }
        fail += 1
      }
    }
    if (ok > 0) {
      message.success(t('attachment.uploadDone', { ok, fail }))
      pending.value = pending.value.filter((row) => row.status !== 'done')
      await load()
      // 全部处理完就关弹窗，有失败则留在弹窗里看错误
      if (fail === 0) showUpload.value = false
    } else if (fail > 0) {
      message.error(t('attachment.uploadAllFailed', { fail }))
    }
  } finally {
    uploading.value = false
  }
}

function openUpload() {
  pending.value = []
  showUpload.value = true
}

// ---- 表格 ----

function formatSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

async function removeItem(item: AttachmentItem) {
  try {
    await deleteAttachment(props.displayId, item.id)
    message.success(t('attachment.deleted'))
    await load()
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

async function download(item: AttachmentItem) {
  try {
    await downloadAttachment(props.displayId, item)
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  }
}

// 下载 / 删除图标按钮：与 CopyButton 同款内联 SVG，不引入图标库
function iconButton(
  innerHTML: string,
  options: { title: string; type?: 'error' | 'default' },
  onClick?: () => void,
) {
  return h(
    NButton,
    {
      size: 'tiny',
      quaternary: true,
      circle: true,
      type: options.type ?? 'default',
      'aria-label': options.title,
      title: options.title,
      onClick,
    },
    {
      icon: () =>
        h('svg', {
          viewBox: '0 0 24 24',
          width: 14,
          height: 14,
          fill: 'none',
          stroke: 'currentColor',
          'stroke-width': 1.8,
          'stroke-linecap': 'round' as const,
          'stroke-linejoin': 'round' as const,
          'aria-hidden': 'true',
          innerHTML,
        }),
    },
  )
}

const downloadIcon =
  '<path d="M12 3v12" /><path d="m7 11 5 5 5-5" /><path d="M5 21h14" />'
const trashIcon =
  '<path d="M3 6h18" /><path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" /><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" /><path d="M10 11v6" /><path d="M14 11v6" />'

const IMAGE_EXT = /\.(png|jpe?g|gif|webp|svg|bmp|avif|ico)$/i

function isImage(item: AttachmentItem): boolean {
  return item.content_type.startsWith('image/') || IMAGE_EXT.test(item.name)
}

// 复制进题面的 markdown：图片用 ![]()，其余用 []()；路径统一 ./attachments/<文件名>
function attachmentMarkdown(item: AttachmentItem): string {
  const path = `./attachments/${item.name}`
  return isImage(item) ? `![${item.name}](${path})` : `[${item.name}](${path})`
}

const columns = computed<DataTableColumns<AttachmentItem>>(() => [
  { title: t('attachment.name'), key: 'name' },
  {
    title: t('attachment.size'),
    key: 'size',
    width: 110,
    render: (row) => formatSize(row.size),
  },
  {
    title: t('attachment.type'),
    key: 'content_type',
    width: 220,
    render: (row) => row.content_type || '-',
  },
  {
    title: t('attachment.time'),
    key: 'created_at',
    width: 180,
    render: (row) => new Date(row.created_at).toLocaleString(),
  },
  {
    title: t('attachment.actions'),
    key: 'actions',
    width: 120,
    render: (row) =>
      h('div', { class: 'row-actions' }, [
        iconButton(
          downloadIcon,
          { title: t('attachment.download') },
          () => download(row),
        ),
        // 复制进题面的 markdown（图片 ![]()、其余 []()）
        h(CopyButton, { text: attachmentMarkdown(row) }),
        // 删除按钮的点击交给 Popconfirm 的 trigger
        h(
          NPopconfirm,
          { onPositiveClick: () => removeItem(row) },
          {
            trigger: () =>
              iconButton(trashIcon, { title: t('attachment.delete'), type: 'error' }),
            default: () => t('attachment.deleteConfirm'),
          },
        ),
      ]),
  },
])

const pendingColumns = computed<DataTableColumns<Pending>>(() => [
  { title: t('attachment.name'), key: 'name', render: (row) => row.file.name },
  {
    title: t('attachment.size'),
    key: 'size',
    width: 110,
    render: (row) => formatSize(row.file.size),
  },
  {
    title: t('attachment.uploadStatus'),
    key: 'status',
    render: (row) => {
      const map: Record<Pending['status'], string> = {
        pending: t('attachment.uploadPending'),
        uploading: t('attachment.uploadUploading'),
        done: t('attachment.uploadDoneRow'),
        failed: row.error || t('attachment.uploadFailed'),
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
            { size: 'tiny', quaternary: true, onClick: () => removePending(row.id) },
            { default: () => t('attachment.cancel') },
          ),
  },
])

load()
</script>

<template>
  <div class="attachments-pane">
    <div class="toolbar">
      <n-button type="primary" @click="openUpload">
        {{ t('attachment.uploadPick') }}
      </n-button>
    </div>

    <n-data-table :columns="columns" :data="items" :loading="loading" size="small" />

    <n-modal
      :show="showUpload"
      preset="card"
      style="width: 720px"
      :title="t('attachment.uploadTitle')"
      @update:show="(value: boolean) => (showUpload = value)"
    >
      <n-upload
        multiple
        :default-upload="false"
        :show-file-list="false"
        @update:file-list="onPick"
      >
        <n-button>{{ t('attachment.uploadChoose') }}</n-button>
      </n-upload>
      <n-data-table
        v-if="pending.length > 0"
        :columns="pendingColumns"
        :data="pending"
        size="small"
        class="pending-table"
      />
      <div class="modal-actions">
        <n-button :disabled="uploading" @click="showUpload = false">
          {{ t('attachment.cancel') }}
        </n-button>
        <n-button type="primary" :loading="uploading" :disabled="!canUpload" @click="submitUpload">
          {{ t('attachment.uploadSubmit') }}
        </n-button>
      </div>
    </n-modal>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 16px;
}

.pending-table {
  margin-top: 12px;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}

.row-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
</style>
