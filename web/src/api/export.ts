import { getToken } from './request'

/** 导出题目包的下载路径（整题 zip）。 */
export function problemPackagePath(displayId: string): string {
  return `/api/problems/${encodeURIComponent(displayId)}/export`
}

/**
 * 按指定平台格式下载整题 zip：直链 <a download>，浏览器原生下载带进度，
 * 下载端点接受 ?token=（同源相对路径，token 不落到外站）。
 */
export function downloadProblemPackage(displayId: string, format: string): void {
  const url = new URL(problemPackagePath(displayId), window.location.origin)
  url.searchParams.set('format', format)
  const token = getToken()
  if (token) url.searchParams.set('token', token)
  const anchor = document.createElement('a')
  anchor.href = `${url.pathname}${url.search}`
  anchor.download = `${displayId}-${format === 'generic' ? 'package' : format}.zip`
  anchor.click()
}
