<script setup lang="ts">
import { computed, h, ref, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import {
  NConfigProvider,
  NMessageProvider,
  NDialogProvider,
  NButton,
  NDropdown,
  NModal,
  NMenu,
  NA,
  NTooltip,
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
import { useSessionStore } from './stores/session'
import { useAuthModalStore } from './stores/authModal'
import AuthForm from './components/AuthForm.vue'

const authModalStore = useAuthModalStore()
const session = useSessionStore()

const route = useRoute()
const router = useRouter()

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

const localeOptions = computed(() =>
  locales.map((item) => ({
    label: item.label,
    key: item.value,
    disabled: item.value === locale.value,
  })),
)

function chooseLocale(key: string | number) {
  locale.value = key as Locale
}

const currentLocaleLabel = computed(
  () => locales.find((item) => item.value === locale.value)?.label ?? '',
)

// 退出：清 token（登录态经 session store 实时同步 UI）并回首页，避免当前页残留登录后数据
function logout() {
  session.logout()
  if (route.path !== '/') router.push('/')
}

// 登录 / 注册成功：关掉弹框，回到唤起前的页面（未登录时被 401 打断的场景）
function onAuthSuccess() {
  const target = authModalStore.consumeRedirect()
  authModalStore.close()
  if (target && target !== route.fullPath) router.replace(target)
}

// modal 打开瞬间记录当前页面，登录成功后回跳；store 不反向依赖 router，在这里集中记录
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev === null && mode !== null) authModalStore.setRedirect(route.fullPath)
  },
)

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
      <n-dialog-provider>
      <header class="topbar" :class="{ 'topbar--interactive': authModalStore.modal !== null }">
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
            <n-tooltip>
              <template #trigger>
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
              </template>
              {{ t('common.language') }}：{{ currentLocaleLabel }}
            </n-tooltip>
            <n-tooltip>
              <template #trigger>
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
              </template>
              {{ theme === 'light' ? t('theme.toDark') : t('theme.toLight') }}
            </n-tooltip>
            <n-tooltip>
              <template #trigger>
                <a
                  class="help-link"
                  href="https://oi-wiki.org/tools/testlib/"
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label="Help"
                >
                  ?
                </a>
              </template>
              {{ t('common.help') }}
            </n-tooltip>
            <template v-if="!session.loggedIn">
              <n-button quaternary @click="authModalStore.open('login')">
                {{ t('auth.loginTitle') }}
              </n-button>
              <n-button type="primary" @click="authModalStore.open('register')">
                {{ t('auth.registerTitle') }}
              </n-button>
            </template>
            <template v-else>
              <span class="topbar-user">{{ session.username }}</span>
              <n-button quaternary @click="logout">
                {{ t('auth.logout') }}
              </n-button>
            </template>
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
          @success="onAuthSuccess"
          @switch-mode="authModalStore.open($event)"
        />
      </n-modal>

      <main class="page">
        <RouterView />
      </main>
      </n-dialog-provider>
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

/* auth modal 打开时顶栏保持在遮罩之上：自动弹出的登录框不应锁死顶栏
  （naive-ui modal 的 z-index 从 2000 起递增，登录卡片垂直居中，不会与 48px 的顶栏重叠） */
.topbar--interactive {
  z-index: 3001;
}

.topbar-user {
  color: var(--fg-muted);
  font-size: 13px;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.help-link {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  color: var(--fg-muted);
  text-decoration: none;
  font-size: 14px;
}

.help-link:hover {
  color: var(--accent);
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
