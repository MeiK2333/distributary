const TOKEN_KEY = 'token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY)
}

/** 后端返回的非 2xx 响应；data 为响应体（JSON 或原始文本），message 优先取其中的 detail 字符串。 */
export class ApiError extends Error {
  readonly status: number
  readonly data: unknown

  constructor(status: number, data: unknown) {
    const detail =
      typeof data === 'object' ? (data as { detail?: unknown } | null)?.detail : undefined
    super(
      typeof detail === 'string' ? detail : typeof data === 'string' ? data : JSON.stringify(data),
    )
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
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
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
