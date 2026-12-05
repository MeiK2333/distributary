<script setup lang="ts">
import { defineAsyncComponent, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, NPopconfirm, NSelect, useMessage } from 'naive-ui'
import {
  createCodeAsset,
  deleteCodeAsset,
  listCodeAssets,
  updateCodeAsset,
} from '@/api/problems'
import { ApiError } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'
import CopyButton from '@/components/CopyButton.vue'

// 编辑器（CodeMirror）体积较大，按需加载
const CodeEditor = defineAsyncComponent(() => import('./code-editor/CodeEditor.vue'))

const props = defineProps<{ displayId: string }>()

const { t } = useI18n()
const message = useMessage()
const authModalStore = useAuthModalStore()

const languageOptions = [
  { label: 'Python', value: 'python' },
  { label: 'C++', value: 'cpp' },
  { label: 'Java', value: 'java' },
]

// 每题最多一个 Generator：有就加载进来编辑，没有就新建
const assetId = ref<number | null>(null)
const language = ref('python')
const code = ref('')
const loading = ref(false)
const saving = ref(false)

async function load() {
  if (!props.displayId) return
  loading.value = true
  assetId.value = null
  language.value = 'python'
  code.value = ''
  try {
    const data = await listCodeAssets(props.displayId, 'generator', 1, 1)
    const item = data.items[0]
    if (item) {
      assetId.value = item.id
      language.value = item.language
      code.value = item.code
    }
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

watch(() => props.displayId, load, { immediate: true })

watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) load()
  },
)

async function save() {
  if (saving.value) return
  saving.value = true
  try {
    if (assetId.value !== null) {
      await updateCodeAsset(props.displayId, 'generator', assetId.value, {
        language: language.value,
        code: code.value,
      })
      message.success(t('codeAssets.updated'))
    } else {
      const created = await createCodeAsset(props.displayId, 'generator', {
        language: language.value,
        code: code.value,
      })
      assetId.value = created.id
      message.success(t('codeAssets.created'))
    }
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    saving.value = false
  }
}

const deleting = ref(false)

async function remove() {
  if (assetId.value === null || deleting.value) return
  deleting.value = true
  try {
    await deleteCodeAsset(props.displayId, 'generator', assetId.value)
    message.success(t('codeAssets.deleted'))
    assetId.value = null
    code.value = ''
  } catch (err) {
    message.error(err instanceof ApiError ? err.message : t('problems.errFallback'))
  } finally {
    deleting.value = false
  }
}

defineExpose({ load })
</script>

<template>
  <div class="toolbar">
    <n-select
      v-model:value="language"
      :options="languageOptions"
      size="small"
      style="width: 140px"
    />
    <div class="toolbar-actions">
      <CopyButton :text="code" />
      <n-popconfirm @positive-click="remove">
        <template #trigger>
          <n-button size="small" :loading="deleting" :disabled="assetId === null">
            {{ t('codeAssets.delete') }}
          </n-button>
        </template>
        {{ t('codeAssets.deleteConfirm') }}
      </n-popconfirm>
      <n-button size="small" type="primary" :loading="saving" @click="save">
        {{ t('codeAssets.save') }}
      </n-button>
    </div>
  </div>
  <CodeEditor v-model="code" :language="language" :lines="24" />
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.toolbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
</style>
