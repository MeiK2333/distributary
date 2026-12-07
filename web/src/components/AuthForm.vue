<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, NForm, NFormItem, NInput, useMessage } from 'naive-ui'
import { login, register } from '@/api/auth'
import { apiErrorMessage } from '@/utils/errorMessage'

const props = defineProps<{ mode: 'login' | 'register' }>()
const emit = defineEmits<{ success: []; switchMode: [mode: 'login' | 'register'] }>()

const { t } = useI18n()
const message = useMessage()

const username = ref('')
const password = ref('')
const submitting = ref(false)

async function submit() {
  submitting.value = true
  try {
    if (props.mode === 'login') {
      await login(username.value, password.value)
    } else {
      await register(username.value, password.value)
      await login(username.value, password.value)
    }
    emit('success')
  } catch (e) {
    message.error(apiErrorMessage(e, t))
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <n-form class="auth-form" :show-label="false" @submit.prevent="submit">
    <n-form-item :show-feedback="false">
      <n-input
        v-model:value="username"
        :placeholder="t('auth.username')"
        :maxlength="64"
        autocomplete="username"
        :input-props="{ autocomplete: 'username' }"
      />
    </n-form-item>
    <n-form-item :show-feedback="false">
      <n-input
        v-model:value="password"
        type="password"
        show-password-on="click"
        :placeholder="t('auth.password')"
        :maxlength="128"
        :input-props="{ autocomplete: mode === 'login' ? 'current-password' : 'new-password' }"
      />
    </n-form-item>
    <n-button attr-type="submit" type="primary" block :loading="submitting" :disabled="submitting">
      {{ t(`auth.${mode}Submit`) }}
    </n-button>
    <n-button
      quaternary
      block
      size="small"
      @click="emit('switchMode', mode === 'login' ? 'register' : 'login')"
    >
      {{ t(mode === 'login' ? 'auth.toRegister' : 'auth.toLogin') }}
    </n-button>
  </n-form>
</template>

<style scoped>
.auth-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
</style>
