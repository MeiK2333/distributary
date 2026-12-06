import { clearToken, getToken, ApiError } from './request'

/** 导出题目包的下载路径（整题 zip）。 */
export function problemPackagePath(displayId: string): string {
  return `/api/problems/${encodeURIComponent(displayId)}/export`
}

/** 按指定平台格式下载整题 zip 并触发浏览器保存（fetch + blob，自动带 JWT）。 */
export async function downloadProblemPackage(
  displayId: string,
  format: string,
): Promise<void> {
  const path = `/api/problems/${encodeURIComponent(displayId)}/export?format=${encodeURIComponent(format)}`
  const response = await fetch(path, {
    headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
  })
  if (!response.ok) {
    let data: unknown = await response.text()
    try {
      data = JSON.parse(data as string)
    } catch {
      // 保留原始文本
    }
    if (response.status === 401) clearToken()
    throw new ApiError(response.status, data)
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${displayId}-${format === 'generic' ? 'package' : format}.zip`
  anchor.click()
  URL.revokeObjectURL(url)
}
