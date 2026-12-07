<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { NButton, NResult } from 'naive-ui'
import { useRouter } from 'vue-router'

const { t } = useI18n()
const router = useRouter()
</script>

<template>
  <n-result status="404" :title="t('notFound.title')" :description="t('notFound.desc')">
    <template #footer>
      <n-button type="primary" @click="router.push('/')">{{ t('notFound.back') }}</n-button>
    </template>
  </n-result>
</template>
