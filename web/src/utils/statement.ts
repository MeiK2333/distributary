import DOMPurify from 'dompurify'
import MarkdownIt from 'markdown-it'
import type { DisplayFormat } from '@/api/problems'

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })

function escapeHtml(text: string): string {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}

/**
 * 把题面内容按所选格式渲染为安全的 HTML。
 * - html：出题人手写的 HTML，经 DOMPurify 白名单消毒后输出
 * - markdown：markdown-it 渲染（不信任内嵌 HTML），再消毒
 * - latex：按纯文本转义输出，数学公式由 KaTeX auto-render 在 DOM 上二次渲染
 * - plain：纯文本转义
 */
export function renderStatement(content: string, format: DisplayFormat): string {
  if (!content) return ''
  switch (format) {
    case 'html':
      return DOMPurify.sanitize(content)
    case 'markdown':
      return DOMPurify.sanitize(md.render(content))
    case 'latex':
      return `<p>${escapeHtml(content).replaceAll(/\n/g, '<br>')}</p>`
    case 'plain':
    default:
      return `<p>${escapeHtml(content).replaceAll(/\n/g, '<br>')}</p>`
  }
}
