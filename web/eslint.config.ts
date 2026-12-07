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
