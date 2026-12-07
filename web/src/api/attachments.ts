import { getToken, request } from './request'

export interface AttachmentItem {
  id: number
  name: string
  size: number
  content_type: string
  created_at: string
  updated_at: string
}

function attachmentUrl(displayId: string, itemId?: number): string {
  const base = `/api/problems/${encodeURIComponent(displayId)}/attachments`
  return itemId === undefined ? base : `${base}/${itemId}`
}

export function listAttachments(displayId: string): Promise<AttachmentItem[]> {
  return request<AttachmentItem[]>(attachmentUrl(displayId))
}

/** 上传一个附件（multipart，字段名 file）。 */
export function uploadAttachment(displayId: string, file: File): Promise<AttachmentItem> {
  const form = new FormData()
  form.set('file', file)
  return request<AttachmentItem>(attachmentUrl(displayId), { method: 'POST', body: form })
}

export function deleteAttachment(displayId: string, itemId: number): Promise<void> {
  return request<void>(attachmentUrl(displayId, itemId), { method: 'DELETE' })
}

/** 附件的相对下载路径（按文件名），题面里手动引用时直接拼这个（下载需登录态）。 */
export function attachmentDownloadPath(displayId: string, name: string): string {
  return `/api/problems/${encodeURIComponent(displayId)}/attachments/${encodeURIComponent(name)}`
}

/** 下载附件内容并触发浏览器保存：直链 <a download> + ?token=（下载端点接受查询参数）。 */
export function downloadAttachment(displayId: string, item: AttachmentItem): void {
  const url = new URL(attachmentDownloadPath(displayId, item.name), window.location.origin)
  const token = getToken()
  if (token) url.searchParams.set('token', token)
  const anchor = document.createElement('a')
  anchor.href = `${url.pathname}${url.search}`
  anchor.download = item.name
  anchor.click()
}

/**
 * 给容器内指向本站附件下载接口的 <img> 补 ?token= 查询参数：
 * <img> 无法携带 Authorization 头，下载端点接受 ?token= 二选一。
 * 同时覆盖 /api/problems/... 与短路由 /problems/.../attachments/... 两种形态
 * （后者是题面里 ./attachments/<name> 相对解析出来的路径）。
 * token 只出现在已登录页面的 DOM 里，不会写进题面源文。
 */
export function authorizeAttachmentImages(root: ParentNode): void {
  const token = getToken()
  if (!token) return
  root.querySelectorAll<HTMLImageElement>('img[src]').forEach((img) => {
    const src = img.getAttribute('src')
    if (!src) return
    let url: URL
    try {
      url = new URL(src, window.location.origin)
    } catch {
      return
    }
    if (url.origin !== window.location.origin) return
    const short = /^\/problems\/[^/]+\/attachments\/.+/.test(url.pathname)
    const api = url.pathname.startsWith('/api/problems/')
    if (!(api || short) || !url.pathname.includes('/attachments/')) return
    if (!url.searchParams.has('token')) {
      url.searchParams.set('token', token)
      img.src = `${url.pathname}${url.search}${url.hash}`
    }
  })
}

/**
 * 在 HTML 字符串阶段给指向附件下载接口的 <img> src 补 ?token=。
 * 必须在 v-html 插入 DOM 之前做：img 一进 DOM 浏览器就发请求，DOM 阶段
 * 再补参第一次请求必 401（authorizationAttachmentImages 只是兜底）。
 * 覆盖绝对 /api 路径、短路由绝对路径与 ./attachments/... 相对路径。
 */
export function authorizeAttachmentHtml(html: string): string {
  const token = getToken()
  if (!token) return html
  return html.replace(
    /(src=)(["'])([^"']*)\2/g,
    (match, eq: string, quote: string, url: string) => {
      if (url.includes('token=')) return match
      // 只改写指向本站附件下载接口的 src；外站 URL（含 token= 检查）一律不动
      let parsed: URL
      try {
        parsed = new URL(url, window.location.origin)
      } catch {
        return match
      }
      if (parsed.origin !== window.location.origin) return match
      const short = /^\/problems\/[^/]+\/attachments\/.+/.test(parsed.pathname)
      const api = parsed.pathname.startsWith('/api/problems/')
      if (!(api || short) || !parsed.pathname.includes('/attachments/')) return match
      const sep = url.includes('?') ? '&' : '?'
      return `${eq}${quote}${url}${sep}token=${encodeURIComponent(token)}${quote}`
    },
  )
}
