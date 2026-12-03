import { createI18n } from 'vue-i18n'
import en from './locales/en.json'
import zhCN from './locales/zh-CN.json'
import zhTW from './locales/zh-TW.json'

export const locales = [
  { value: 'zh-CN', label: '简体中文' },
  { value: 'zh-TW', label: '繁體中文' },
  { value: 'en', label: 'English' },
] as const

export type Locale = (typeof locales)[number]['value']

function detect(): Locale {
  const stored = localStorage.getItem('locale')
  if (stored && stored in messages) return stored as Locale
  return navigator.language.toLowerCase().startsWith('zh') ? 'zh-CN' : 'en'
}

const messages = { 'zh-CN': zhCN, 'zh-TW': zhTW, en }

export const i18n = createI18n({
  legacy: false,
  locale: detect(),
  fallbackLocale: 'zh-CN',
  messages,
})
