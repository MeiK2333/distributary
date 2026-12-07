import { ref } from 'vue'
import { defineStore } from 'pinia'

export type AuthModalMode = 'login' | 'register'

/** 登录 / 注册模态框全局状态，供任意页面唤起（如接口 401 时跳登录）。 */
export const useAuthModalStore = defineStore('authModal', () => {
  const modal = ref<AuthModalMode | null>(null)
  // 唤起登录框时的页面路径：登录成功后回到来路，不丢失用户原本要去的页面。
  // 由 App.vue 在 modal 打开时写入（避免 store 反向依赖 router 形成循环引用）
  const redirect = ref<string | null>(null)

  function open(mode: AuthModalMode) {
    modal.value = mode
  }

  function close() {
    modal.value = null
  }

  function setRedirect(path: string) {
    redirect.value = path
  }

  /** 取走来路路径（取走即清空）；无记录时返回 null。 */
  function consumeRedirect(): string | null {
    const value = redirect.value
    redirect.value = null
    return value
  }

  return { modal, redirect, open, close, setRedirect, consumeRedirect }
})
