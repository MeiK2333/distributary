import { ref } from 'vue'
import { defineStore } from 'pinia'

export type AuthModalMode = 'login' | 'register'

/** 登录 / 注册模态框全局状态，供任意页面唤起（如接口 401 时跳登录）。 */
export const useAuthModalStore = defineStore('authModal', () => {
  const modal = ref<AuthModalMode | null>(null)

  function open(mode: AuthModalMode) {
    modal.value = mode
  }

  function close() {
    modal.value = null
  }

  return { modal, open, close }
})
