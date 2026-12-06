<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { NButton } from 'naive-ui'
import { getToken } from '@/api/request'
import { useAuthModalStore } from '@/stores/authModal'

const { t } = useI18n()
const router = useRouter()
const authModalStore = useAuthModalStore()

// 首页不请求任何接口，登录态只读本地 token；登录框关闭（含登录成功）后重算
const loggedIn = ref(!!getToken())
watch(
  () => authModalStore.modal,
  (mode, prev) => {
    if (prev !== null && mode === null) loggedIn.value = !!getToken()
  },
)

// 未登录去注册 / 登录，已登录进题目列表
const actions = computed(() =>
  loggedIn.value
    ? [{ label: t('home.cta.enter'), primary: true, run: () => router.push('/problems') }]
    : [
        {
          label: t('auth.registerTitle'),
          primary: true,
          run: () => authModalStore.open('register'),
        },
        { label: t('auth.loginTitle'), primary: false, run: () => authModalStore.open('login') },
      ],
)

// 线性图标：24×24、stroke 1.8，与 ProblemsView / TestsPane 的内联 svg 风格一致
const iconProps = {
  viewBox: '0 0 24 24',
  width: 24,
  height: 24,
  fill: 'none',
  stroke: 'currentColor',
  'stroke-width': 1.8,
  'stroke-linecap': 'round' as const,
  'stroke-linejoin': 'round' as const,
  // 模板里按 SVGAttributes 校验，aria-hidden 要是字面量类型
  'aria-hidden': 'true' as const,
}

// key 即 i18n 后缀（home.flow.<key> / home.features.<key>），icon 是 svg path 的 d
const flow = [
  { key: 'statement', icon: 'M7 3h7l4 4v14H7z M14 3v4h4 M10 12h5 M10 16h5' },
  { key: 'generator', icon: 'M4 5h16v14H4z M8 10l3 2.5-3 2.5 M13 15h4' },
  { key: 'validator', icon: 'M12 3l7 3v5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z M9 11.5l2 2 4-4' },
  {
    key: 'solver',
    icon: 'M7 7h10v10H7z M10 10h4v4h-4z M10 4v3 M14 4v3 M10 17v3 M14 17v3 M4 10h3 M4 14h3 M17 10h3 M17 14h3',
  },
  { key: 'checker', icon: 'M12 4v16 M8 20h8 M5 7h14 M5 7l-3 6h6z M19 7l-3 6h6z' },
  { key: 'export', icon: 'M12 3v10 M8 7l4-4 4 4 M4 13v7h16v-7' },
]

const features = [
  { key: 'sandbox', icon: 'M12 3l8 4.5v9L12 21l-8-4.5v-9z M4 7.5l8 4.5 8-4.5 M12 12v9' },
  { key: 'testlib', icon: 'M8 7l-5 5 5 5 M16 7l5 5-5 5 M13.5 5l-3 14' },
  { key: 'pipeline', icon: 'M3 12h4l3-7 4 14 3-7h4' },
  { key: 'export', icon: 'M12 3v10 M8 7l4-4 4 4 M4 13v7h16v-7' },
]
</script>

<template>
  <div class="home">
    <section class="hero">
      <img class="logo" src="/favicon.svg" alt="" />
      <h1>distributary</h1>
      <p class="tagline">{{ t('home.tagline') }}</p>
      <p class="subtitle">{{ t('home.subtitle') }}</p>
      <div class="actions">
        <n-button
          v-for="action in actions"
          :key="action.label"
          :type="action.primary ? 'primary' : 'default'"
          size="large"
          @click="action.run()"
        >
          {{ action.label }}
        </n-button>
      </div>
    </section>

    <section class="block">
      <h2>{{ t('home.flow.title') }}</h2>
      <ol class="grid flow">
        <li v-for="step in flow" :key="step.key">
          <span class="icon">
            <svg v-bind="iconProps"><path :d="step.icon" /></svg>
          </span>
          <h3>{{ t(`home.flow.${step.key}.title`) }}</h3>
          <p>{{ t(`home.flow.${step.key}.desc`) }}</p>
        </li>
      </ol>
    </section>

    <section class="block">
      <h2>{{ t('home.features.title') }}</h2>
      <ul class="grid features">
        <li v-for="feature in features" :key="feature.key">
          <span class="icon">
            <svg v-bind="iconProps"><path :d="feature.icon" /></svg>
          </span>
          <h3>{{ t(`home.features.${feature.key}.title`) }}</h3>
          <p>{{ t(`home.features.${feature.key}.desc`) }}</p>
        </li>
      </ul>
    </section>

    <section class="block closing">
      <h2>{{ t('home.closing.title') }}</h2>
      <div class="actions">
        <n-button
          v-for="action in actions"
          :key="action.label"
          :type="action.primary ? 'primary' : 'default'"
          size="large"
          @click="action.run()"
        >
          {{ action.label }}
        </n-button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.hero {
  padding: 40px 0 8px;
  text-align: center;
}

.logo {
  width: 72px;
  height: 72px;
}

.hero h1 {
  margin: 16px 0 8px;
  font-size: 40px;
  letter-spacing: -0.02em;
}

.tagline {
  margin: 0 0 12px;
  font-size: 22px;
  font-weight: 600;
}

.subtitle {
  max-width: 640px;
  margin: 0 auto 28px;
  color: var(--fg-muted);
  line-height: 1.7;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 12px;
}

.block {
  margin-top: 48px;
}

.block h2 {
  margin: 0 0 16px;
  font-size: 18px;
}

.grid {
  display: grid;
  gap: 16px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.flow {
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
}

.features {
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
}

.grid li {
  padding: 16px;
  border-radius: 8px;
  background: var(--bg);
}

.icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 12%, transparent);
}

.grid h3 {
  margin: 12px 0 4px;
  font-size: 15px;
}

.grid p {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--fg-muted);
}

.closing {
  padding-top: 32px;
  border-top: 1px solid var(--border);
  text-align: center;
}

.closing h2 {
  margin-bottom: 20px;
}
</style>
