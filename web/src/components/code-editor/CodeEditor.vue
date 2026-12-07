<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  autocompletion,
  closeBrackets,
  closeBracketsKeymap,
  completionKeymap,
} from '@codemirror/autocomplete'
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentWithTab,
  toggleComment,
} from '@codemirror/commands'
import {
  bracketMatching,
  foldGutter,
  foldKeymap,
  indentOnInput,
  indentUnit,
} from '@codemirror/language'
import { highlightSelectionMatches } from '@codemirror/search'
import { Compartment, EditorState, type Extension } from '@codemirror/state'
import {
  crosshairCursor,
  drawSelection,
  dropCursor,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  keymap,
  lineNumbers,
  rectangularSelection,
  type ViewUpdate,
} from '@codemirror/view'
import { loadLanguage } from './languages'
import { editorTheme, highlightExtension } from './theme'

// 相当于 codemirror 元包的 basicSetup，但不打包搜索面板（Ctrl+F）与 lint：
// 这里的代码以粘贴为主，不需要编辑器内搜索，Ctrl+F 交回浏览器
const baseExtensions: Extension = [
  lineNumbers(),
  highlightActiveLineGutter(),
  highlightSpecialChars(),
  history(),
  foldGutter(),
  drawSelection(),
  dropCursor(),
  EditorState.allowMultipleSelections.of(true),
  indentOnInput(),
  bracketMatching(),
  closeBrackets(),
  autocompletion(),
  rectangularSelection(),
  crosshairCursor(),
  highlightActiveLine(),
  highlightSelectionMatches(),
  keymap.of([
    ...closeBracketsKeymap,
    ...defaultKeymap,
    ...historyKeymap,
    ...foldKeymap,
    ...completionKeymap,
  ]),
]

const props = withDefaults(
  defineProps<{
    modelValue: string
    language?: string
    readonly?: boolean
    lines?: number
  }>(),
  { language: '', readonly: false, lines: 14 },
)

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const host = ref<HTMLDivElement | null>(null)
let view: EditorView | null = null
let themeObserver: MutationObserver | null = null

// 需要热切换的扩展各占一个 compartment
const languageConf = new Compartment()
const editingConf = new Compartment()
const highlightConf = new Compartment()

// 只读态保留 focus 与选区（可选中复制），但不绑定任何改写文档的按键，Tab 按浏览器默认移出焦点
function editingExtension(readonly: boolean): Extension {
  if (readonly) return EditorState.readOnly.of(true)
  return keymap.of([indentWithTab, { key: 'Mod-/', run: toggleComment }])
}

// 语言包异步加载，切换时只应用最后一次请求的结果
let languageRequest = 0

async function applyLanguage(key: string) {
  const request = ++languageRequest
  const extension = await loadLanguage(key)
  if (request === languageRequest) view?.dispatch({ effects: languageConf.reconfigure(extension) })
}

// 祖先元素（如 naive-ui 弹窗的入场动画）带 transform 的过渡结束后重新测量，
// 否则会按缩放中的尺寸计算光标与坐标映射
function onAncestorTransitionEnd(event: TransitionEvent) {
  if (host.value && event.target instanceof Element && event.target.contains(host.value)) {
    view?.requestMeasure()
  }
}

onMounted(() => {
  if (!host.value) return
  view = new EditorView({
    parent: host.value,
    state: EditorState.create({
      doc: props.modelValue,
      extensions: [
        baseExtensions,
        editorTheme,
        indentUnit.of('    '),
        EditorView.lineWrapping,
        EditorView.updateListener.of((update: ViewUpdate) => {
          if (update.docChanged) emit('update:modelValue', update.state.doc.toString())
        }),
        languageConf.of([]),
        editingConf.of(editingExtension(props.readonly)),
        highlightConf.of(highlightExtension()),
      ],
    }),
  })
  void applyLanguage(props.language)
  document.addEventListener('transitionend', onAncestorTransitionEnd, true)

  themeObserver = new MutationObserver(() => {
    view?.dispatch({ effects: highlightConf.reconfigure(highlightExtension()) })
  })
  themeObserver.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme'],
  })
})

onBeforeUnmount(() => {
  document.removeEventListener('transitionend', onAncestorTransitionEnd, true)
  themeObserver?.disconnect()
  view?.destroy()
  view = null
})

watch(
  () => props.language,
  (key) => {
    void applyLanguage(key)
  },
)

watch(
  () => props.readonly,
  (readonly) => {
    view?.dispatch({ effects: editingConf.reconfigure(editingExtension(readonly)) })
  },
)

watch(
  () => props.modelValue,
  (value) => {
    if (!view) return
    const current = view.state.doc.toString()
    // 编辑器自己触发的更新与外部值一致，不分发以免光标跳动
    if (value === current) return
    view.dispatch({
      changes: { from: 0, to: current.length, insert: value },
      selection: { anchor: value.length },
    })
  },
)
</script>

<template>
  <div ref="host" class="code-editor" :style="{ '--editor-lines': lines }" />
</template>

<style scoped>
.code-editor {
  width: 100%;
}
</style>
