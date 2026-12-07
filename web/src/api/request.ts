const TOKEN_KEY = 'token'

/** token 变更（登录 / 401 清除 / 登出）时派发，供响应式登录态（stores/session.ts）同步 UI。 */
export const TOKEN_CHANGED_EVENT = 'dsh:token-changed'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
  window.dispatchEvent(new Event(TOKEN_CHANGED_EVENT))
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY)
  window.dispatchEvent(new Event(TOKEN_CHANGED_EVENT))
}

/** detail 是字符串就用它；是对象（如构建失败带 build_log）就取其中的 message。 */
function errorMessage(data: unknown, detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (typeof detail === 'object' && detail !== null) {
    const message = (detail as { message?: unknown }).message
    if (typeof message === 'string') return message
  }
  return typeof data === 'string' ? data : JSON.stringify(data)
}

/** 后端返回的非 2xx 响应；data 为响应体（JSON 或原始文本），message 优先取其中的 detail。 */
export class ApiError extends Error {
  readonly status: number
  readonly data: unknown

  constructor(status: number, data: unknown) {
    const detail =
      typeof data === 'object' ? (data as { detail?: unknown } | null)?.detail : undefined
    super(errorMessage(data, detail))
    this.name = 'ApiError'
    this.status = status
    this.data = data
  }
}

interface RequestOptions {
  method?: string
  body?: unknown
  query?: Record<string, string | number | boolean | undefined>
}

/** 统一请求入口：路径以 / 开头（如 /api/problems），相对路径走 Vite 代理。 */
export async function request<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, query } = options

  const url = new URL(path, window.location.origin)
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined) url.searchParams.set(key, String(value))
  }

  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }

  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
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

  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}
