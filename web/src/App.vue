<script setup lang="ts">
import { computed, h, ref, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  NConfigProvider,
  NMessageProvider,
  NButton,
  NDropdown,
  NModal,
  NMenu,
  NA,
  type MenuOption,
  darkTheme,
  zhCN,
  zhTW,
  enUS,
  dateZhCN,
  dateZhTW,
  dateEnUS,
} from 'naive-ui'
import { locales, type Locale } from './i18n'
import { getToken, clearToken } from './api/request'
import { useAuthModalStore } from './stores/authModal'
import AuthForm from './components/AuthForm.vue'

const authModalStore = useAuthModalStore()

const route = useRoute()
const router = useRouter()

// localStorage 不触发响应式，跟随路由刷新登录状态
const loggedIn = ref(!!getToken())
watch(
  () => route.path,
  () => {
    loggedIn.value = !!getToken()
  },
)

const { t, locale } = useI18n()

watch(
  locale,
  (value) => {
    localStorage.setItem('locale', value)
    document.documentElement.lang = value
  },
  { immediate: true },
)

type Theme = 'light' | 'dark'

const stored = localStorage.getItem('theme') as Theme | null
const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
const theme = ref<Theme>(stored ?? (prefersDark ? 'dark' : 'light'))

watchEffect(() => {
  document.documentElement.dataset.theme = theme.value
  localStorage.setItem('theme', theme.value)
})

// Naive UI 主题跟随应用的亮 / 暗主题
const naiveTheme = computed(() => (theme.value === 'dark' ? darkTheme : null))

// Naive UI 内置文案（分页 "/page" 等）跟随应用语言
const naiveLocales = { 'zh-CN': zhCN, 'zh-TW': zhTW, en: enUS } as const
const naiveDates = { 'zh-CN': dateZhCN, 'zh-TW': dateZhTW, en: dateEnUS } as const
const naiveLocale = computed(() => naiveLocales[locale.value as Locale])
const naiveDateLocale = computed(() => naiveDates[locale.value as Locale])

function toggleTheme() {
  theme.value = theme.value === 'light' ? 'dark' : 'light'
}

const localeOptions = locales.map((item) => ({ label: item.label, key: item.value }))

function chooseLocale(key: string | number) {
  locale.value = key as Locale
}

function logout() {
  clearToken()
  loggedIn.value = false
}

// 顶部导航菜单：key 即路由路径
const menuOptions = computed<MenuOption[]>(() => [
  { label: t('menu.home'), key: '/' },
  { label: t('menu.problems'), key: '/problems' },
])

// 菜单项标签渲染为 NA 链接：保留 href 供中键 / 新标签打开；
// 左键 preventDefault，由 NMenu 的 update:value 走路由跳转
function renderLabel(option: MenuOption) {
  return h(
    NA,
    {
      href: String(option.key),
      style: 'text-decoration: none',
      onClick: (e: MouseEvent) => e.preventDefault(),
    },
    () => option.label as string,
  )
}

const activeMenu = computed(() => {
  if (route.path === '/') return '/'
  if (route.path.startsWith('/problems')) return '/problems'
  return null
})

function onMenuSelect(key: string) {
  router.push(key)
}
</script>

<template>
  <n-config-provider :theme="naiveTheme" :locale="naiveLocale" :date-locale="naiveDateLocale">
    <n-message-provider placement="top">
      <header class="topbar">
        <div class="topbar-inner">
          <div class="topbar-left">
            <n-menu
              mode="horizontal"
              :options="menuOptions"
              :value="activeMenu"
              :render-label="renderLabel"
              @update:value="onMenuSelect"
            />
          </div>
          <div class="topbar-right">
            <n-dropdown
              trigger="click"
              :options="localeOptions"
              :value="locale"
              @select="chooseLocale"
            >
              <n-button quaternary circle aria-label="Language">
                <template #icon>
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
                </template>
              </n-button>
            </n-dropdown>
            <n-button
              quaternary
              circle
              :aria-label="theme === 'light' ? t('theme.toDark') : t('theme.toLight')"
              @click="toggleTheme"
            >
              <template #icon>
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
                  <path
                    d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"
                  />
                </svg>
              </template>
            </n-button>
            <template v-if="!loggedIn">
              <n-button quaternary @click="authModalStore.open('login')">
                {{ t('auth.loginTitle') }}
              </n-button>
              <n-button type="primary" @click="authModalStore.open('register')">
                {{ t('auth.registerTitle') }}
              </n-button>
            </template>
            <n-button v-else quaternary @click="logout">
              {{ t('auth.logout') }}
            </n-button>
          </div>
        </div>
      </header>

      <n-modal
        :show="authModalStore.modal !== null"
        preset="card"
        style="width: 380px"
        :title="t(`auth.${authModalStore.modal === 'register' ? 'register' : 'login'}Title`)"
        @update:show="authModalStore.close()"
      >
        <AuthForm
          :mode="authModalStore.modal === 'register' ? 'register' : 'login'"
          @success="
            () => {
              authModalStore.close()
              loggedIn = true
            }
          "
          @switch-mode="authModalStore.open($event)"
        />
      </n-modal>

      <main class="page">
        <RouterView />
      </main>
    </n-message-provider>
  </n-config-provider>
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

.theme-icon {
  width: 16px;
  height: 16px;
}

/* 主体区域：顶部栏之下留 margin，与背景色区分层级 */
.page {
  max-width: 1400px;
  margin: 24px auto;
  padding: 24px;
  background: var(--bg-elevated);
  border: 1px solid var(--border);
  border-radius: 4px;
  box-sizing: border-box;
}
</style>
