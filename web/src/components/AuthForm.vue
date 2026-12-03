<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { NButton, NForm, NFormItem, NInput } from 'naive-ui'
import { login, register } from '@/api/auth'
import { ApiError } from '@/api/request'

const props = defineProps<{ mode: 'login' | 'register' }>()
const emit = defineEmits<{ success: []; switchMode: [mode: 'login' | 'register'] }>()

const { t } = useI18n()

const username = ref('')
const password = ref('')
const error = ref('')
const submitting = ref(false)

// 后端 detail → 本地化文案
const errorKeys: Record<string, string> = {
  'invalid credentials': 'auth.errInvalidCredentials',
  'username already exists': 'auth.errUsernameExists',
}

async function submit() {
  error.value = ''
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
    if (e instanceof ApiError) {
      // 后端错误体形如 {detail: "..."}，取 detail 映射本地化文案
      const detail =
        typeof e.data === 'string' ? e.data : (e.data as { detail?: string } | null)?.detail
      error.value = t(errorKeys[detail ?? ''] ?? 'auth.errFallback')
    } else {
      error.value = t('auth.errFallback')
    }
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
    <p v-if="error" class="error">{{ error }}</p>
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

.error {
  margin: 0;
  font-size: 13px;
  color: #e5484d;
}

:root[data-theme='dark'] .error {
  color: #ff6369;
}
</style>
