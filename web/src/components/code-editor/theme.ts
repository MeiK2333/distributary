import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import type { Extension } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { tags } from '@lezer/highlight'

const monoFont = "'Cascadia Code', 'JetBrains Mono', Consolas, 'Courier New', monospace"

// 结构色全部引用 App.vue 的主题变量，亮 / 暗切换时无需重建编辑器；
// 高度由宿主元素的 --editor-lines 决定（.cm-content 上下各 4px 内边距）
export const editorTheme = EditorView.theme({
  '&': {
    color: 'var(--fg)',
    backgroundColor: 'var(--bg-elevated)',
    fontFamily: monoFont,
    fontSize: '13px',
    lineHeight: '1.6',
    border: '1px solid var(--border)',
    borderRadius: '4px',
    height: 'calc(var(--editor-lines, 14) * 1.6em + 8px)',
  },
  '&.cm-focused': {
    outline: 'none',
    borderColor: 'var(--accent)',
    boxShadow: '0 0 0 2px color-mix(in srgb, var(--accent) 25%, transparent)',
  },
  '.cm-scroller': {
    fontFamily: monoFont,
    lineHeight: '1.6',
    overflow: 'auto',
  },
  '.cm-content': { caretColor: 'var(--accent)' },
  '.cm-cursor, .cm-dropCursor': { borderLeftColor: 'var(--accent)' },
  // drawSelection 绘制的选区与原生 ::selection 保持一致
  '&.cm-focused:not(.cm-using-cursor) .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection':
    {
      backgroundColor: 'color-mix(in srgb, var(--accent) 24%, transparent)',
    },
  '.cm-gutters': {
    backgroundColor: 'var(--bg)',
    color: 'var(--fg-muted)',
    borderRight: '1px solid var(--border)',
  },
  '.cm-activeLineGutter': { backgroundColor: 'color-mix(in srgb, var(--accent) 10%, transparent)' },
  '.cm-activeLine': { backgroundColor: 'color-mix(in srgb, var(--accent) 8%, transparent)' },
  '.cm-selectionMatch': { backgroundColor: 'color-mix(in srgb, var(--accent) 15%, transparent)' },
  '.cm-matchingBracket': {
    backgroundColor: 'color-mix(in srgb, var(--accent) 20%, transparent)',
    outline: 'none',
  },
  '.cm-nonmatchingBracket': { backgroundColor: 'color-mix(in srgb, #d03050 30%, transparent)' },
  '.cm-foldPlaceholder': {
    backgroundColor: 'transparent',
    border: 'none',
    color: 'var(--fg-muted)',
  },
  // 搜索面板
  '.cm-panels': { backgroundColor: 'var(--bg-elevated)', color: 'var(--fg)' },
  '.cm-panels-top': { borderBottom: '1px solid var(--border)' },
  '.cm-panels-bottom': { borderTop: '1px solid var(--border)' },
  '.cm-panel': { fontFamily: monoFont, fontSize: '12px' },
  '.cm-textfield': {
    fontSize: '12px',
    color: 'var(--fg)',
    backgroundColor: 'var(--bg)',
    border: '1px solid var(--border)',
    borderRadius: '3px',
    padding: '2px 6px',
  },
  '.cm-button': {
    fontSize: '12px',
    color: 'var(--fg)',
    backgroundImage: 'none',
    backgroundColor: 'var(--bg)',
    border: '1px solid var(--border)',
    borderRadius: '3px',
    padding: '2px 8px',
  },
  // 自动补全弹层
  '.cm-tooltip': {
    backgroundColor: 'var(--bg-elevated)',
    border: '1px solid var(--border)',
    borderRadius: '4px',
  },
  '.cm-tooltip-autocomplete > ul > li[aria-selected]': {
    color: 'var(--fg)',
    backgroundColor: 'color-mix(in srgb, var(--accent) 20%, transparent)',
  },
})

// 语法配色需要两套（CSS 变量无法表达 token 颜色），亮色 / 暗色各一份
const lightHighlight = HighlightStyle.define([
  {
    tag: [
      tags.keyword,
      tags.controlKeyword,
      tags.definitionKeyword,
      tags.moduleKeyword,
      tags.operatorKeyword,
      tags.meta,
      tags.modifier,
    ],
    color: '#cf222e',
  },
  {
    tag: [tags.comment, tags.lineComment, tags.blockComment],
    color: '#6e7781',
    fontStyle: 'italic',
  },
  { tag: [tags.string, tags.special(tags.string), tags.regexp, tags.character], color: '#0a3069' },
  { tag: [tags.number, tags.bool, tags.null, tags.atom], color: '#0550ae' },
  {
    tag: [
      tags.function(tags.definition(tags.variableName)),
      tags.function(tags.variableName),
      tags.function(tags.propertyName),
    ],
    color: '#8250df',
  },
  {
    tag: [tags.typeName, tags.className, tags.namespace, tags.definition(tags.typeName)],
    color: '#953800',
  },
  { tag: tags.definition(tags.variableName), color: '#953800' },
  { tag: [tags.propertyName, tags.attributeName], color: '#0550ae' },
])

const darkHighlight = HighlightStyle.define([
  {
    tag: [
      tags.keyword,
      tags.controlKeyword,
      tags.definitionKeyword,
      tags.moduleKeyword,
      tags.operatorKeyword,
      tags.meta,
      tags.modifier,
    ],
    color: '#ff7b72',
  },
  {
    tag: [tags.comment, tags.lineComment, tags.blockComment],
    color: '#8b949e',
    fontStyle: 'italic',
  },
  { tag: [tags.string, tags.special(tags.string), tags.regexp, tags.character], color: '#a5d6ff' },
  { tag: [tags.number, tags.bool, tags.null, tags.atom], color: '#79c0ff' },
  {
    tag: [
      tags.function(tags.definition(tags.variableName)),
      tags.function(tags.variableName),
      tags.function(tags.propertyName),
    ],
    color: '#d2a8ff',
  },
  {
    tag: [tags.typeName, tags.className, tags.namespace, tags.definition(tags.typeName)],
    color: '#ffa657',
  },
  { tag: tags.definition(tags.variableName), color: '#ffa657' },
  { tag: [tags.propertyName, tags.attributeName], color: '#79c0ff' },
])

// 跟随 App.vue 写在 <html data-theme> 上的主题
export function isDarkTheme(): boolean {
  return document.documentElement.dataset.theme === 'dark'
}

export function highlightExtension(): Extension {
  return syntaxHighlighting(isDarkTheme() ? darkHighlight : lightHighlight)
}
