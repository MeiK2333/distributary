<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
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
      const detail = typeof e.data === 'string' ? e.data : (e.data as { detail?: string } | null)?.detail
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
  <form class="auth-form" @submit.prevent="submit">
    <h1 class="title">{{ t(`auth.${mode}Title`) }}</h1>
    <label class="field">
      <span class="label">{{ t('auth.username') }}</span>
      <input
        v-model="username"
        type="text"
        required
        minlength="3"
        maxlength="64"
        pattern="[A-Za-z0-9_-]+"
        :title="t('auth.usernameHint')"
        autocomplete="username"
      />
    </label>
    <label class="field">
      <span class="label">{{ t('auth.password') }}</span>
      <input
        v-model="password"
        type="password"
        required
        minlength="6"
        maxlength="128"
        :autocomplete="mode === 'login' ? 'current-password' : 'new-password'"
      />
    </label>
    <p v-if="error" class="error">{{ error }}</p>
    <button class="submit" type="submit" :disabled="submitting">
      {{ t(`auth.${mode}Submit`) }}
    </button>
    <button
      class="switch"
      type="button"
      @click="emit('switchMode', mode === 'login' ? 'register' : 'login')"
    >
      {{ t(mode === 'login' ? 'auth.toRegister' : 'auth.toLogin') }}
    </button>
  </form>
</template>

<style scoped>
.auth-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 360px;
  margin: 0 auto;
}

.title {
  margin: 0;
  font-size: 18px;
  text-align: center;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.label {
  font-size: 14px;
  color: var(--fg-muted);
}

input {
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: var(--bg-elevated);
  color: var(--fg);
  font-size: 14px;
}

input:focus {
  outline: none;
  border-color: var(--accent);
}

.error {
  margin: 0;
  font-size: 13px;
  color: #e5484d;
}

:root[data-theme='dark'] .error {
  color: #ff6369;
}

.submit {
  height: 36px;
  border: none;
  border-radius: 4px;
  background: var(--accent);
  color: #fff;
  font-size: 14px;
  cursor: pointer;
  transition: opacity 0.15s;
}

.submit:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.switch {
  border: none;
  background: transparent;
  padding: 0;
  font-size: 13px;
  color: var(--fg-muted);
  text-align: center;
  text-decoration: none;
  cursor: pointer;
}

.switch:hover {
  color: var(--accent);
}
</style>
