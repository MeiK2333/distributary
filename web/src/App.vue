<script setup lang="ts">
import { ref, watchEffect } from 'vue'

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
</script>

<template>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="topbar-left">
        <RouterLink class="brand" to="/">Distributary</RouterLink>
        <nav class="nav">
          <RouterLink class="nav-link" to="/">首页</RouterLink>
          <RouterLink class="nav-link" to="/problems">题目</RouterLink>
        </nav>
      </div>
      <div class="topbar-right">
        <button
          class="theme-toggle"
          type="button"
          :aria-label="theme === 'light' ? '切换到暗色主题' : '切换到亮色主题'"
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
      </div>
    </div>
  </header>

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

.theme-toggle {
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

.theme-toggle:hover {
  color: var(--fg);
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
  min-height: calc(100vh - 120px);
  box-sizing: border-box;
}
</style>
