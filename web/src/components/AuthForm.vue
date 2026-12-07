<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  NButton,
  NForm,
  NFormItem,
  NInput,
  useMessage,
  type FormInst,
  type FormRules,
} from 'naive-ui'
import { login, register } from '@/api/auth'
import { apiErrorMessage } from '@/utils/errorMessage'
import { useSessionStore } from '@/stores/session'

const props = defineProps<{ mode: 'login' | 'register' }>()
const emit = defineEmits<{ success: []; switchMode: [mode: 'login' | 'register'] }>()

const { t } = useI18n()
const message = useMessage()
const session = useSessionStore()

const formRef = ref<FormInst | null>(null)
const form = reactive({ username: '', password: '', confirm: '' })
const submitting = ref(false)

// 切换登录 / 注册时清掉残留输入与校验状态
watch(
  () => props.mode,
  () => {
    form.password = ''
    form.confirm = ''
    formRef.value?.restoreValidation()
  },
)

// 与后端 UserCreate 的约束保持一致（username 3-64、[A-Za-z0-9_-]；password 6-128）
const rules = computed<FormRules>(() => {
  if (props.mode !== 'register') return {}
  const registerRules: FormRules = {
    username: [
      { required: true, message: t('auth.usernameHint'), trigger: ['blur', 'input'] },
      {
        validator: (_rule, value: string) =>
          value.length < 3 || value.length > 64 || !/^[A-Za-z0-9_-]+$/.test(value)
            ? new Error(t('auth.usernameHint'))
            : true,
        trigger: ['blur', 'input'],
      },
    ],
    password: [
      {
        validator: (_rule, value: string) =>
          value.length < 6 ? new Error(t('auth.passwordHint')) : true,
        trigger: ['blur', 'input'],
      },
    ],
    confirm: [
      {
        validator: (_rule, value: string) =>
          value === form.password ? true : new Error(t('auth.confirmMismatch')),
        trigger: ['blur', 'input'],
      },
    ],
  }
  return registerRules
})

async function submit() {
  if (props.mode === 'register') {
    try {
      await formRef.value?.validate()
    } catch {
      return
    }
  }
  submitting.value = true
  try {
    if (props.mode === 'login') {
      const name = await login(form.username, form.password)
      // 兼容未返回用户名的旧后端：退回用户输入
      session.setUsername(name || form.username)
    } else {
      await register(form.username, form.password)
      const name = await login(form.username, form.password)
      session.setUsername(name || form.username)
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
  <n-form ref="formRef" class="auth-form" :model="form" :rules="rules" :show-label="false" @submit.prevent="submit">
    <n-form-item path="username" :show-feedback="mode === 'register'">
      <n-input
        v-model:value="form.username"
        :placeholder="t('auth.username')"
        :maxlength="64"
        autocomplete="username"
        :input-props="{ autocomplete: 'username' }"
      />
    </n-form-item>
    <n-form-item path="password" :show-feedback="mode === 'register'">
      <n-input
        v-model:value="form.password"
        type="password"
        show-password-on="click"
        :placeholder="t('auth.password')"
        :maxlength="128"
        :input-props="{ autocomplete: mode === 'login' ? 'current-password' : 'new-password' }"
      />
    </n-form-item>
    <n-form-item v-if="mode === 'register'" path="confirm">
      <n-input
        v-model:value="form.confirm"
        type="password"
        show-password-on="click"
        :placeholder="t('auth.confirmPassword')"
        :maxlength="128"
        :input-props="{ autocomplete: 'new-password' }"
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
