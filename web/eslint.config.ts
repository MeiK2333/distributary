import { globalIgnores } from 'eslint/config'
import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import pluginVue from 'eslint-plugin-vue'
import pluginOxlint from 'eslint-plugin-oxlint'
import skipFormatting from 'eslint-config-prettier/flat'

// To allow more languages other than `ts` in `.vue` files, uncomment the following lines:
// import { configureVueProject } from '@vue/eslint-config-typescript'
// configureVueProject({ scriptLangs: ['ts', 'tsx'] })
// More info at https://github.com/vuejs/eslint-config-typescript/#advanced-setup

export default defineConfigWithVueTs(
  {
    name: 'app/files-to-lint',
    files: ['**/*.{vue,ts,mts,tsx}'],
  },

  globalIgnores(['**/dist/**', '**/dist-ssr/**', '**/coverage/**']),

  ...pluginVue.configs['flat/essential'],
  vueTsConfigs.recommended,

  {
    name: 'app/no-undef-components',
    files: ['**/*.vue'],
    rules: {
      // 模板里用了未 import 的组件会被当成原生自定义元素静默渲染（生产事故：
      // n-dialog-provider 漏 import，vue-tsc / 构建都不报错），这里升级为 lint 错误
      // RouterView 由 app.use(router) 全局注册，规则不认识
      'vue/no-undef-components': ['error', { ignorePatterns: ['RouterView'] }],
    },
  },

  ...pluginOxlint.buildFromOxlintConfigFile('.oxlintrc.json'),

  {
    name: 'app/restricted-imports',
    files: ['**/*.{vue,ts,tsx}'],
    ignores: ['src/components/code-editor/**'],
    rules: {
      // CodeMirror 只允许在 code-editor 封装内使用，业务组件一律走 CodeEditor.vue
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            { group: ['@codemirror/*', 'codemirror'], message: '业务组件请使用 components/code-editor/CodeEditor.vue 封装。' },
          ],
        },
      ],
    },
  },

  skipFormatting,
)
