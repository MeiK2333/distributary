<script setup lang="ts">
import { ref, watch, watchEffect } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { locales, type Locale } from './i18n'
import { getToken, clearToken } from './api/request'
import AuthForm from './components/AuthForm.vue'

const route = useRoute()

// localStorage 不触发响应式，跟随路由刷新登录状态
const loggedIn = ref(!!getToken())
watch(
  () => route.path,
  () => {
    loggedIn.value = !!getToken()
  },
)

const { t, locale } = useI18n()

watch(locale, (value) => {
  localStorage.setItem('locale', value)
  document.documentElement.lang = value
}, { immediate: true })

type Theme = 'light' | 'dark'

const stored = localStorage.getItem('theme') as Theme | null
const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
const theme = ref<Theme>(stored ?? (prefersDark ? 'dark' : 'light'))

watchEffect(() => {
  document.documentElement.dataset.theme = theme.value
  localStorage.setItem('theme', theme.value)
})

function toggleTheme() {
  theme.value = theme.value === 'light' ? 'dark' : 'light'
}

const localeMenuOpen = ref(false)

function chooseLocale(value: Locale) {
  locale.value = value
  localeMenuOpen.value = false
}

// 登录 / 注册模态框：null 表示关闭
const authModal = ref<'login' | 'register' | null>(null)

function onAuthSuccess() {
  authModal.value = null
  loggedIn.value = true
}

function logout() {
  clearToken()
  loggedIn.value = false
}
</script>

<template>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="topbar-left">
        <RouterLink class="brand" to="/">Distributary</RouterLink>
        <nav class="nav">
          <RouterLink class="nav-link" to="/">{{ t('menu.home') }}</RouterLink>
          <RouterLink class="nav-link" to="/problems">{{ t('menu.problems') }}</RouterLink>
        </nav>
      </div>
      <div class="topbar-right">
        <div class="locale">
          <button
            class="icon-btn"
            type="button"
            aria-label="Language"
            @click="localeMenuOpen = !localeMenuOpen"
          >
            <svg
              class="theme-icon"
              aria-hidden="true"
              focusable="false"
              viewBox="0 0 24 24"
              fill="currentColor"
            >
              <path d="M0 0h24v24H0z" fill="none" />
              <path
                d="M12.87 15.07l-2.54-2.51.03-.03c1.74-1.94 2.98-4.17 3.71-6.53H17V4h-7V2H8v2H1v1.99h11.17C11.5 7.92 10.44 9.75 9 11.35 8.07 10.32 7.3 9.19 6.69 8h-2c.73 1.63 1.73 3.17 2.98 4.56l-5.09 5.02L4 19l5-5 3.11 3.11.76-2.04zM18.5 10h-2L12 22h2l1.12-3h4.75L21 22h2l-4.5-12zm-2.62 7l1.62-4.33L19.12 17h-3.24z"
              />
            </svg>
          </button>
          <Transition name="fade">
            <ul v-if="localeMenuOpen" class="locale-menu">
              <li v-for="item in locales" :key="item.value">
                <button
                  class="locale-option"
                  :class="{ active: locale === item.value }"
                  type="button"
                  @click="chooseLocale(item.value)"
                >
                  {{ item.label }}
                </button>
              </li>
            </ul>
          </Transition>
          <div v-if="localeMenuOpen" class="locale-overlay" @click="localeMenuOpen = false" />
        </div>
        <button
          class="icon-btn"
          type="button"
          :aria-label="theme === 'light' ? t('theme.toDark') : t('theme.toLight')"
          @click="toggleTheme"
        >
          <svg
            v-if="theme === 'light'"
            class="theme-icon"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
          </svg>
          <svg
            v-else
            class="theme-icon"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.5"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
          </svg>
        </button>
        <template v-if="!loggedIn">
          <button class="text-btn" type="button" @click="authModal = 'login'">
            {{ t('auth.loginTitle') }}
          </button>
          <button class="text-btn primary" type="button" @click="authModal = 'register'">
            {{ t('auth.registerTitle') }}
          </button>
        </template>
        <button v-else class="text-btn" type="button" @click="logout">
          {{ t('auth.logout') }}
        </button>
      </div>
    </div>
  </header>

  <Teleport to="body">
    <div v-if="authModal" class="modal-overlay" @click.self="authModal = null">
      <div class="modal" role="dialog" aria-modal="true">
        <button class="modal-close" type="button" aria-label="Close" @click="authModal = null">
          ✕
        </button>
        <AuthForm :mode="authModal" @success="onAuthSuccess" @switch-mode="authModal = $event" />
      </div>
    </div>
  </Teleport>

  <main class="page">
    <RouterView />
  </main>
</template>

<style>
:root {
  --bg: #f4f4f4;
  --bg-elevated: #ffffff;
  --fg: #1a1a1a;
  --fg-muted: #6b6b6b;
  --border: #e0e0e0;
  --accent: #2f6fed;
}

:root[data-theme='dark'] {
  --bg: #191919;
  --bg-elevated: #232323;
  --fg: #eaeaea;
  --fg-muted: #9b9b9b;
  --border: #333333;
  --accent: #6a9bff;
}

body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font-family: 'Inter', 'Segoe UI', 'Microsoft YaHei', sans-serif;
}
</style>

<style scoped>
.topbar {
  position: sticky;
  top: 0;
  z-index: 10;
  background: var(--bg-elevated);
  border-bottom: 1px solid var(--border);
}

.topbar-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 48px;
  padding: 0 20px;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 28px;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.brand {
  font-weight: 700;
  letter-spacing: 0.5px;
  color: var(--fg);
  text-decoration: none;
}

.nav {
  display: flex;
  align-items: center;
  gap: 24px;
}

.nav-link {
  color: var(--fg-muted);
  font-size: 14px;
  text-decoration: none;
  transition: color 0.15s;
}

.nav-link:hover {
  color: var(--fg);
}

.nav-link.router-link-active {
  color: var(--accent);
}

.icon-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  background: transparent;
  color: var(--fg-muted);
  padding: 6px;
  cursor: pointer;
  transition: color 0.15s;
}

.icon-btn:hover {
  color: var(--fg);
}

.theme-icon {
  width: 16px;
  height: 16px;
}

.locale {
  position: relative;
}

.locale-overlay {
  position: fixed;
  inset: 0;
  z-index: 20;
}

.locale-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 21;
  margin: 0;
  padding: 4px;
  list-style: none;
  min-width: 120px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-radius: 4px;
  box-shadow: 0 4px 12px rgb(0 0 0 / 12%);
}

.locale-option {
  display: block;
  width: 100%;
  padding: 6px 12px;
  border: none;
  border-radius: 3px;
  background: transparent;
  color: var(--fg-muted);
  font-size: 14px;
  text-align: left;
  cursor: pointer;
  transition: color 0.15s, background-color 0.15s;
}

.locale-option:hover {
  color: var(--fg);
  background: var(--bg);
}

.locale-option.active {
  color: var(--accent);
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.15s;
}

.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

.text-btn {
  height: 30px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: 4px;
  background: transparent;
  color: var(--fg-muted);
  font-size: 13px;
  cursor: pointer;
  transition: color 0.15s, border-color 0.15s;
}

.text-btn:hover {
  color: var(--fg);
  border-color: var(--fg-muted);
}

.text-btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #fff;
}

.text-btn.primary:hover {
  opacity: 0.9;
}

.modal-overlay {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 15vh;
  background: rgb(0 0 0 / 40%);
}

.modal {
  position: relative;
  width: 380px;
  max-width: calc(100vw - 32px);
  padding: 28px 24px 20px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-radius: 6px;
  box-shadow: 0 12px 32px rgb(0 0 0 / 24%);
  box-sizing: border-box;
}

.modal-close {
  position: absolute;
  top: 10px;
  right: 10px;
  border: none;
  background: transparent;
  color: var(--fg-muted);
  font-size: 14px;
  line-height: 1;
  padding: 4px;
  cursor: pointer;
  transition: color 0.15s;
}

.modal-close:hover {
  color: var(--fg);
}

/* 主体区域：顶部栏之下留 margin，与背景色区分层级 */
.page {
  max-width: 1400px;
  margin: 24px auto;
  padding: 24px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-radius: 4px;
  min-height: calc(100vh - 120px);
  box-sizing: border-box;
}
</style>
