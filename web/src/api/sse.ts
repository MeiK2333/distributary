import { ApiError, clearToken, getToken } from './request'

interface SseOptions {
  signal?: AbortSignal
}

/** 解析单个事件块：按行提取 event: 与 data:（data 可能多行，用 \n join），忽略空行与 : 开头的注释行（心跳）。 */
function parseBlock(block: string, onEvent: (event: string, data: unknown) => void): void {
  let event = 'message'
  const dataLines: string[] = []
  for (const rawLine of block.split('\n')) {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (line === '' || line.startsWith(':')) continue
    if (line.startsWith('event:')) {
      event = line.slice('event:'.length).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice('data:'.length).trimStart())
    }
  }
  if (dataLines.length === 0) return
  const raw = dataLines.join('\n')
  let data: unknown = raw
  try {
    data = JSON.parse(raw) as unknown
  } catch {
    // 非 JSON 的 data 保持原始字符串
  }
  onEvent(event, data)
}

/** fetch 版 SSE 客户端：EventSource 不支持自定义 Authorization 头，这里手动读流解析。 */
export async function streamSse(
  path: string,
  onEvent: (event: string, data: unknown) => void,
  options: SseOptions = {},
): Promise<void> {
  const url = new URL(path, window.location.origin)
  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`

  const response = await fetch(url, { headers, signal: options.signal })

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

  const reader = response.body?.getReader()
  if (!reader) {
    throw new Error('响应没有可读的流内容')
  }

  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      // 事件以空行（\n\n）分隔，逐块解析后从缓冲区移除
      let index: number
      while ((index = buffer.indexOf('\n\n')) !== -1) {
        const block = buffer.slice(0, index)
        buffer = buffer.slice(index + 2)
        parseBlock(block, onEvent)
      }
    }
    // 流结束时把缓冲区里剩余的未完块也解析掉
    buffer += decoder.decode()
    if (buffer) parseBlock(buffer, onEvent)
  } finally {
    reader.releaseLock()
  }
}
