import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { clearToken, getToken, setToken, TOKEN_CHANGED_EVENT } from '@/api/request'

const USERNAME_KEY = 'username'

/** 读取用户名；"undefined" 是历史版本写入的脏数据，按无用户名处理。 */
function readUsername(): string | null {
  const stored = localStorage.getItem(USERNAME_KEY)
  return stored && stored !== 'undefined' ? stored : null
}

/** 响应式登录态：localStorage 不触发视图更新，这里统一收口，401 清除 / 登录 / 登出都能实时反映到 UI。 */
export const useSessionStore = defineStore('session', () => {
  const token = ref<string | null>(getToken())
  // 用户名供顶栏展示；随 token 一同清理
  const username = ref<string | null>(readUsername())

  window.addEventListener(TOKEN_CHANGED_EVENT, () => {
    token.value = getToken()
  })

  const loggedIn = computed(() => token.value !== null)

  function setUsername(name: string | undefined | null) {
    // 防御：接口未返回用户名时不要写入 "undefined"
    if (!name) return
    username.value = name
    localStorage.setItem(USERNAME_KEY, name)
  }

  function login(newToken: string, name?: string) {
    setToken(newToken)
    token.value = newToken
    setUsername(name)
  }

  function logout() {
    clearToken()
    token.value = null
    username.value = null
    localStorage.removeItem(USERNAME_KEY)
  }

  return { token, username, loggedIn, login, setUsername, logout }
})
