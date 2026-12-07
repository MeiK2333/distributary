import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { clearToken, getToken, setToken, TOKEN_CHANGED_EVENT } from '@/api/request'

/** 响应式登录态：localStorage 不触发视图更新，这里统一收口，401 清除 / 登录 / 登出都能实时反映到 UI。 */
export const useSessionStore = defineStore('session', () => {
  const token = ref<string | null>(getToken())

  window.addEventListener(TOKEN_CHANGED_EVENT, () => {
    token.value = getToken()
  })

  const loggedIn = computed(() => token.value !== null)

  function login(newToken: string) {
    setToken(newToken)
    token.value = newToken
  }

  function logout() {
    clearToken()
    token.value = null
  }

  return { token, loggedIn, login, logout }
})
